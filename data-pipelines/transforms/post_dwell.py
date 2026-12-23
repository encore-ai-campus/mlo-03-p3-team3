"""게시물별 하루 체류 시간 집계 (#256, docs/design/behavior-events.md §9.1).

  python data-pipelines/transforms/post_dwell.py --date 2026-12-22 --file day.jsonl

- 행동 이벤트로 tmi_analytics.post_dwell_daily의 그날 행을 모두 바꾼다. 여러 번 돌려도 같다.
- 하루는 한국 시간 0시부터 24시까지다. 끝나지 않은 날은 계산하지 않는다.
- 접속 주소는 환경 변수 ANALYTICS_DATABASE_URL로 받는다. tmi.posts 읽기와 tmi_analytics 쓰기
  권한이 필요하다.
- 입력은 한 줄에 메시지 하나인 파일이다. MongoDB 저장 형식(#251)이 정해지면 read_file()과
  같은 함수를 더한다.
"""

import argparse
import json
import os
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from statistics import median

from sqlalchemy import bindparam, create_engine, text
from sqlalchemy.engine import Connection, Engine

JOB = "post_dwell_daily"
KST = timedelta(hours=9)
HOME = "home_"
SIMULATED = "feed0257"  # simulation/events가 만든 이벤트의 session_id 앞부분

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


def read_file(path: Path) -> Iterator[dict]:
    with path.open(encoding="utf-8") as lines:
        for line in lines:
            if line.strip():
                yield json.loads(line)


def collect(events: Iterable[dict], day: date, simulated: bool = False) -> dict[int, PostDay]:
    """그날의 이벤트만 글별로 모은다. 같은 이벤트가 두 번 와도 한 번만 센다."""
    start = datetime(day.year, day.month, day.day, tzinfo=UTC) - KST
    end = start + timedelta(days=1)
    posts: dict[int, PostDay] = {}
    seen: set[str] = set()
    for event in events:
        kind = event["event_type"]
        if kind not in ("post.exposed", "post.viewed", "video.watched"):
            continue
        # 가상 데이터와 실제 데이터를 섞지 않는다.
        if event["session_id"].startswith(SIMULATED) != simulated:
            continue
        if not start <= datetime.fromisoformat(event["occurred_at"]) < end:
            continue
        if event["event_id"] in seen:
            continue
        seen.add(event["event_id"])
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
        "computed_at": datetime.now(UTC).replace(tzinfo=None),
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
    db.execute(
        text("DELETE FROM tmi_analytics.post_dwell_daily WHERE stat_date = :day"), {"day": day}
    )
    insert = text(
        f"INSERT INTO tmi_analytics.post_dwell_daily ({', '.join(COLUMNS)}) "
        f"VALUES ({', '.join(':' + name for name in COLUMNS)})"
    )
    for first in range(0, len(rows), 1000):
        db.execute(insert, rows[first : first + 1000])


def run(
    engine: Engine, events: Iterable[dict], day: date, simulated: bool = False
) -> dict[str, int]:
    """그날을 다시 계산해 바꾼다. 실패하면 이전 결과가 그대로 남는다."""
    started = {"job": JOB, "day": day, "now": datetime.now(UTC).replace(tzinfo=None)}
    with engine.begin() as db:
        run_id = db.execute(
            text(
                "INSERT INTO tmi_analytics.pipeline_runs "
                "(job, partition_dt, is_backfill, status, rows_written, started_at) "
                "VALUES (:job, :day, 0, 'running', 0, :now)"
            ),
            started,
        ).lastrowid
    status, rows = "failed", []
    try:
        posts = collect(events, day, simulated)
        if not posts:
            # 입력을 잘못 넣었을 때 이미 계산한 날을 지우지 않는다.
            raise SystemExit(f"{day}의 이벤트가 없습니다. 저장된 결과는 바꾸지 않았습니다.")
        with engine.begin() as db:
            lengths = {} if simulated else post_lengths(db, sorted(posts))
            # 수집 API는 글이 있는지 확인하지 않는다. 없는 글과 노출 기록이 없는 글은 뺀다.
            known = {
                post_id: post
                for post_id, post in posts.items()
                if post.content_type and (simulated or post_id in lengths)
            }
            rows = [
                summarize(day, post_id, post, lengths.get(post_id))
                for post_id, post in sorted(known.items())
            ]
            replace_day(db, day, rows)
        status = "success"
    finally:
        with engine.begin() as db:
            db.execute(
                text(
                    "UPDATE tmi_analytics.pipeline_runs SET status = :status, "
                    "rows_written = :rows, ended_at = :now WHERE id = :id"
                ),
                {
                    "status": status,
                    "rows": len(rows) if status == "success" else 0,
                    "now": datetime.now(UTC).replace(tzinfo=None),
                    "id": run_id,
                },
            )
    return {
        "글": len(rows),
        "뺀 글": len(posts) - len(rows),
        "노출": sum(row["exposures"] for row in rows),
        "값이 있는 글": sum(row["dwell_p50_ms"] is not None for row in rows),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="게시물별 하루 체류 시간 집계")
    parser.add_argument("--date", type=date.fromisoformat, required=True, help="한국 시간 날짜")
    parser.add_argument("--file", type=Path, required=True)
    parser.add_argument("--simulated", action="store_true", help="가상 이벤트만 계산(이 PC의 DB만)")
    args = parser.parse_args()
    if args.date >= (datetime.now(UTC) + KST).date():
        raise SystemExit("아직 끝나지 않은 날은 계산하지 않습니다.")
    engine = create_engine(os.environ["ANALYTICS_DATABASE_URL"])
    if args.simulated and engine.url.host not in ("127.0.0.1", "localhost"):
        raise SystemExit("가상 데이터는 이 PC의 DB에만 넣습니다.")
    result = run(engine, read_file(args.file), args.date, args.simulated)
    print(args.date, ", ".join(f"{name} {count:,}" for name, count in result.items()))


if __name__ == "__main__":
    main()
