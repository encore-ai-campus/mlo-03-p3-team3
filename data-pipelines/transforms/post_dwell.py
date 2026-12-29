"""게시물별 하루 체류 시간 집계 (#256, docs/design/behavior-events.md §9.1).

  python data-pipelines/transforms/post_dwell.py --date 2026-12-22 --mongo
  python data-pipelines/transforms/post_dwell.py --date 2026-12-22 --file day.jsonl

- 행동 이벤트로 tmi_admin.post_dwell_daily의 그날 행을 모두 바꾼다. 여러 번 돌려도 같다.
- 하루는 한국 시간 0시부터 24시까지다. 끝나지 않은 날은 계산하지 않는다. --date가 없으면 어제다.
- 서버에서는 tmi-daily@post_dwell.timer가 매일 새벽에 실행한다(README.md).
- 접속 주소는 환경 변수 ANALYTICS_DATABASE_URL로 받는다. tmi.posts 읽기와 tmi_admin 쓰기
  권한이 필요하다.
- 입력은 MongoDB의 user_activities나, 한 줄에 메시지 하나인 파일이다. MongoDB 주소는 환경 변수
  MONGODB_URI로 받고 읽기 권한만 있으면 된다. pymongo는 ingestion/mongodb/requirements.txt에 있다.
"""

from argparse import ArgumentParser
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date
from statistics import median

from daily import (
    events_of,
    insert,
    no_events,
    recorded,
    show,
    start,
    utcnow,
)
from sqlalchemy import bindparam, text
from sqlalchemy.engine import Connection, Engine

JOB = "post_dwell_daily"
KINDS = ("post.exposed", "post.viewed", "video.watched")
HOME = "home_"

# 관심 등급의 위쪽 경계(ms). 마지막 등급은 끝이 없다.
GRADES = (
    ("grade_skip", 500),
    ("grade_skim", 2_000),
    ("grade_view", 5_000),
    ("grade_interest", 15_000),
    ("grade_high", None),
)
# 몇 명만 본 글의 값은 믿기 어려워 비워 둔다.
MIN_SAMPLES = 50
# 예상 소비 시간. 실제 데이터가 쌓이기 전의 가정값이다(§9.1).
CHARS_PER_SECOND = 13
IMAGE_MS = 3_000
MIN_EXPECTED_MS = 1_000
FEED_TEXT = 120  # 피드에는 본문을 여기까지만 보여 준다(posts/service.py의 EXCERPT_LENGTH).
MAX_NORMALIZED = 3

COLUMNS = (
    "stat_date",
    "post_id",
    "content_type",
    "exposures",
    "viewers",
    *(name for name, _ in GRADES),
    "dwell_p50_ms",
    "expected_ms",
    "normalized_p50",
    "detail_views",
    "detail_p50_ms",
    "video_plays",
    "video_completed",
    "video_watch_p50",
    "computed_at",
)


@dataclass
class PostDay:
    """글 하나의 하루. 피드에서 본 것과 상세에서 본 것을 섞지 않는다."""

    content_type: str | None = None
    feed_ms: list[int] = field(default_factory=list)
    detail_ms: list[int] = field(default_factory=list)
    viewers: set[int] = field(default_factory=set)
    detail_views: int = 0
    watched: list[float] = field(default_factory=list)
    completed: int = 0


# ---- 읽기 ----


def collect(events: Iterable[dict], day: date, simulated: bool = False) -> dict[int, PostDay]:
    """그날의 이벤트를 글별로 모은다."""
    posts: dict[int, PostDay] = {}
    for _, event in events_of(events, day, KINDS, simulated, virtual=True):
        kind = event["event_type"]
        payload = event["payload"]
        post = posts.setdefault(payload["post_id"], PostDay())
        if kind == "post.viewed":
            post.detail_views += 1
        elif kind == "video.watched":
            post.watched.append(min(100.0, payload["covered_ms"] / payload["duration_ms"] * 100))
            post.completed += payload["completed"]
        else:
            post.content_type = payload["content_type"]
            if payload["surface"].startswith(HOME):
                post.feed_ms.append(payload["visible_ms"])
                if payload["user_id"] is not None:
                    post.viewers.add(payload["user_id"])
            else:
                post.detail_ms.append(payload["visible_ms"])
    return posts


# ---- 계산 ----


def expected_ms(content_type: str, title: int, content: int) -> int | None:
    """피드에서 이 글을 다 보는 데 걸릴 시간. 동영상은 시청 비율로 보므로 계산하지 않는다."""
    if content_type == "video":
        return None
    reading = (title + min(content, FEED_TEXT)) / CHARS_PER_SECOND * 1000
    return max(MIN_EXPECTED_MS, round(reading + (IMAGE_MS if content_type == "image" else 0)))


def grade_counts(times: list[int]) -> dict[str, int]:
    counts = dict.fromkeys((name for name, _ in GRADES), 0)
    for ms in times:
        counts[next(name for name, limit in GRADES if limit is None or ms < limit)] += 1
    return counts


def middle(values: list, digits: int | None = None):
    """중앙값. 표본이 모자라면 None. 켜 두고 자리를 비운 기록 하나에 흔들리지 않는다."""
    return round(median(values), digits) if len(values) >= MIN_SAMPLES else None


def summarize(day: date, post_id: int, post: PostDay, lengths: tuple[int, int] | None) -> dict:
    expected = expected_ms(post.content_type, *lengths) if lengths else None
    ratios = [min(MAX_NORMALIZED, ms / expected) for ms in post.feed_ms] if expected else []
    return {
        "stat_date": day,
        "post_id": post_id,
        "content_type": post.content_type,
        "exposures": len(post.feed_ms),
        "viewers": len(post.viewers),
        **grade_counts(post.feed_ms),
        "dwell_p50_ms": middle(post.feed_ms),
        "expected_ms": expected,
        "normalized_p50": middle(ratios, 2),
        "detail_views": post.detail_views,
        "detail_p50_ms": middle(post.detail_ms),
        "video_plays": len(post.watched),
        "video_completed": post.completed,
        "video_watch_p50": middle(post.watched, 2),
        "computed_at": utcnow(),
    }


# ---- 저장 ----


def post_lengths(db: Connection, ids: list[int]) -> dict[int, tuple[int, int]]:
    """글 번호별 (제목 글자 수, 본문 글자 수)."""
    query = text(
        "SELECT id, CHAR_LENGTH(title), CHAR_LENGTH(content) FROM tmi.posts WHERE id IN :ids"
    ).bindparams(bindparam("ids", expanding=True))
    found: dict[int, tuple[int, int]] = {}
    for first in range(0, len(ids), 1000):
        for post_id, title, content in db.execute(query, {"ids": ids[first : first + 1000]}):
            found[post_id] = (title, content)
    return found


def replace_day(db: Connection, day: date, rows: list[dict]) -> None:
    delete = text("DELETE FROM tmi_admin.post_dwell_daily WHERE stat_date = :day")
    db.execute(delete, {"day": day})
    insert(db, "post_dwell_daily", COLUMNS, rows)


def run(
    engine: Engine, events: Iterable[dict], day: date, simulated: bool = False
) -> dict[str, int]:
    """그날을 다시 계산해 바꾼다. 실패하면 이전 결과가 그대로 남는다."""
    with recorded(engine, JOB, day) as record:
        posts = collect(events, day, simulated)
        if not posts:
            raise no_events(day)
        with engine.begin() as db:
            lengths = {} if simulated else post_lengths(db, sorted(posts))
            # 수집 API는 글이 있는지 확인하지 않는다. 없는 글과 노출 기록이 없는 글은 뺀다.
            rows = [
                summarize(day, post_id, post, lengths.get(post_id))
                for post_id, post in sorted(posts.items())
                if post.content_type and (simulated or post_id in lengths)
            ]
            replace_day(db, day, rows)
        record["rows"] = len(rows)
    return {
        "글": len(rows),
        "뺀 글": len(posts) - len(rows),
        "노출": sum(row["exposures"] for row in rows),
        "값이 있는 글": sum(row["dwell_p50_ms"] is not None for row in rows),
    }


def main() -> None:
    parser = ArgumentParser(description="게시물별 하루 체류 시간 집계")
    parser.add_argument("--simulated", action="store_true", help="가상 이벤트만 계산(이 PC의 DB만)")
    args, engine, events = start(parser, KINDS)
    if args.simulated and engine.url.host not in ("127.0.0.1", "localhost"):
        raise SystemExit("가상 데이터는 이 PC의 DB에만 넣습니다.")
    show(args.date, run(engine, events, args.date, args.simulated))


if __name__ == "__main__":
    main()
