"""정해 둔 관심사를 계산이 찾고, 그 글이 추천에 나오는지 재는 읽기 전용 스크립트(#429).

사람이 필요할 때 손으로 한 번 실행한다. 예약이 없고, 레이크와 DB에 쓰지 않는다(--out 파일만).

  bash run_batch.sh feed_score_check --roster roster.csv \
      --since 2027-01-01 --until 2027-01-07 --out report.md

- --since, --until: 추천 기록의 날짜. 없으면 어제까지 7일.
- --top: 관심도가 높은 태그를 몇 개까지 볼지. 기본 5(계산이 두는 태그는 회원마다 20개까지).

명단(--roster)은 UTF-8 CSV다. 실제 명단은 저장소에 넣지 않는다.

  user_id,interest,tags,type
  101,여행,여행;캠핑,많이 봄

- tags: 정답 태그. ;로 나눈다. 비우면 interest를 태그로 쓴다.
- type: 회원 유형. 열이 없거나 비면 전체로만 센다.

재는 값

- 관심사를 찾은 회원: 가장 새 mart/user_interest_daily에서 관심도가 0보다 큰 태그 상위 N개에 정답
  태그가 있는 회원. 관심도는 user_interest_live의 규칙 그대로다. 서버가 추천할 때 더하는 '내가 쓴
  글의 태그'와 흔한 태그 낮추기는 넣지 않는다.
- 추천에 뜬 관심 글: clean/feed_served에 담긴 글 가운데 정답 태그가 있는 글. 같은 목록에 두 번
  담긴 글은 한 번 센다. 내보낸 기록이라 화면에서 실제로 본 글은 아니다.
- 한 태그로 쏠린 목록: 목록(feed_request_id) 하나에서 같은 태그가 4개를 넘은 것. 서버의 제한은
  이어지는 20자리 기준이라, 여러 쪽을 넘긴 목록은 규칙을 지켜도 여기에 걸릴 수 있다.
- 관심 반영 켬/끔: ranker_version에 interest-N이 있으면 켬이다. 서버 설정을 뜻하며, 그 회원의
  관심도가 실제로 쓰였는지는 알 수 없다.
- 추천된 이유는 인기, 팔로우, 발굴뿐이다. 관심 태그에서 찾은 글도 인기나 발굴로 남는다.
- 태그는 가장 새 clean/post_hashtags 사본에서 읽는다. 승인 전 태그도 센다. 사본 뒤에 쓴 글은
  태그가 없는 글이 된다. 글을 가져온 곳을 적은 태그는 세지 않는다.
"""

import csv
import os
from argparse import ArgumentParser
from collections import Counter, defaultdict
from datetime import date, timedelta
from pathlib import Path
from typing import NamedTuple

from ad_mart import session
from daily import yesterday
from db_daily import HASHTAGS
from feed_daily import INTEREST, SOURCE_TAG, latest
from lake import CLEAN, Lake
from lake_daily import days_between
from user_interest_live import GOLD, RECENT, SCORE_SQL

SERVED = f"{CLEAN}/feed_served"
TOP = 5
SAME_TAG_LIMIT = 4  # 서버의 추천 규칙(recommend.py)과 같은 값이다.
DAYS = 7
ALL = "전체"
REASONS = {"popular": "인기", "following": "팔로우", "discovery": "발굴", "repost": "리포스트"}


class Member(NamedTuple):
    tags: frozenset[str]
    kind: str | None


class Served(NamedTuple):
    user_id: int
    request_id: str
    post_id: int
    source: str | None
    version: str | None


class Total(NamedTuple):
    members: int  # 추천을 받은 회원
    all_members: int
    hits: int  # 관심 글
    posts: int
    missed: int  # 추천은 받았지만 관심 글이 하나도 없는 회원
    lists: int
    crowded: int


def norm(tag: str) -> str:
    return tag.strip().lower()


def read_roster(path: str | Path) -> dict[int, Member]:
    with open(path, encoding="utf-8-sig", newline="") as file:
        reader = csv.DictReader(file, skipinitialspace=True)
        if missing := {"user_id", "interest", "tags"} - set(reader.fieldnames or ()):
            raise SystemExit(f"명단에 열이 없습니다: {', '.join(sorted(missing))}")
        roster: dict[int, Member] = {}
        for line, row in enumerate(reader, 2):
            written = (row["tags"] or "").strip() or row["interest"] or ""
            tags = frozenset(norm(tag) for tag in written.split(";") if tag.strip())
            number = (row["user_id"] or "").strip()
            if not number.isdecimal() or not tags or int(number) in roster:
                raise SystemExit(f"명단 {line}번째 줄: 번호가 틀렸거나 겹치거나 정답이 없습니다.")
            roster[int(number)] = Member(tags, (row.get("type") or "").strip() or None)
    if not roster:
        raise SystemExit("명단에 회원이 없습니다.")
    return roster


def groups(roster: dict[int, Member]) -> dict[str, set[int]]:
    """전체와 유형별 회원."""
    made = {ALL: set(roster)}
    for kind in sorted({member.kind for member in roster.values() if member.kind}):
        made[kind] = {user for user, member in roster.items() if member.kind == kind}
    return made


def score_found(roster: dict[int, Member], found: dict[int, list[str]]) -> dict[str, tuple]:
    """유형 → (관심사를 찾은 회원 수, 회원 수). found는 회원의 상위 관심 태그다."""
    return {
        name: (sum(not roster[u].tags.isdisjoint(found.get(u, ())) for u in users), len(users))
        for name, users in groups(roster).items()
    }


def score_served(
    roster: dict[int, Member], served: list[Served], tags: dict[int, set[str]]
) -> tuple[dict, dict]:
    """(반영, 유형) → Total과 (반영, 유형, 이유) → (관심 글, 추천 글)."""
    once = {
        (row.user_id, row.request_id, row.post_id): row for row in served if row.user_id in roster
    }.values()
    setting = defaultdict(list)
    for row in once:
        on = any(part.startswith("interest-") for part in (row.version or "").split("/"))
        setting["켬" if on else "끔"].append(row)

    totals, reasons = {}, {}
    source_tag = norm(SOURCE_TAG)
    for on in sorted(setting, reverse=True):  # 켬이 먼저
        for name, users in groups(roster).items():
            rows = [row for row in setting[on] if row.user_id in users]
            if not rows:
                continue
            members, hit_members = set(), set()
            lists: dict[tuple, Counter] = defaultdict(Counter)
            counts: dict[str | None, list[int]] = defaultdict(lambda: [0, 0])
            for row in rows:
                found = tags.get(row.post_id, set()) - {source_tag}
                hit = not roster[row.user_id].tags.isdisjoint(found)
                members.add(row.user_id)
                if hit:
                    hit_members.add(row.user_id)
                lists[row.user_id, row.request_id].update(found)
                counts[row.source][0] += hit
                counts[row.source][1] += 1
            totals[on, name] = Total(
                len(members),
                len(users),
                sum(hit for hit, _ in counts.values()),
                len(rows),
                len(members - hit_members),
                len(lists),
                sum(any(n > SAME_TAG_LIMIT for n in one.values()) for one in lists.values()),
            )
            reasons |= {(on, name, source): tuple(n) for source, n in counts.items()}
    return totals, reasons


def ratio(part: int, whole: int) -> str:
    return f"{part}/{whole} ({part / whole:.1%})" if whole else "0/0 (-)"


def table(head: tuple[str, ...], rows: list[tuple]) -> str:
    lines = [head, ("---",) * len(head), *rows]
    return "\n".join("| " + " | ".join(map(str, line)) + " |" for line in lines)


# ---- Spark: 읽기만 한다 ----


def post_tags(lake: Lake, day: date) -> tuple[dict[int, set[str]], dict[int, str]]:
    """글마다 달린 태그 이름과, 태그 번호의 이름."""
    posts: dict[int, set[str]] = defaultdict(set)
    names: dict[int, str] = {}
    for row in lake.read(HASHTAGS, [day]).select("post_id", "hashtag_id", "tag_name").collect():
        posts[row.post_id].add(norm(row.tag_name))
        names[row.hashtag_id] = norm(row.tag_name)
    return posts, names


def interest_tags(spark, lake: Lake, day: date, users, names: dict[int, str], top: int) -> dict:
    """회원의 관심도 상위 태그. 점수는 스트리밍 작업의 SQL로 내고, 오늘 행동은 더하지 않는다."""
    chosen = spark.createDataFrame([(user,) for user in users], "user_id BIGINT")
    gold = lake.read(INTEREST, [day]).join(chosen, "user_id", "left_semi")
    gold.select(*GOLD).createOrReplaceTempView("gold")
    spark.createDataFrame([], RECENT).createOrReplaceTempView("recent")
    scored = spark.sql(SCORE_SQL).where("interest_type = 'tag' AND score > 0").collect()
    found: dict[int, list[str]] = defaultdict(list)
    for row in sorted(scored, key=lambda r: (-r.score, -r.impression_count, r.interest_id)):
        name = names.get(row.interest_id)
        if name and name != norm(SOURCE_TAG) and len(found[row.user_id]) < top:
            found[row.user_id].append(name)
    return found


def served_rows(spark, lake: Lake, days: list[date], users) -> list[Served]:
    if not days:
        return []
    chosen = spark.createDataFrame([(user,) for user in users], "user_id BIGINT")
    frame = lake.read(SERVED, days).join(chosen, "user_id", "left_semi")
    columns = ("user_id", "feed_request_id", "post_id", "candidate_source", "ranker_version")
    return [Served(*row) for row in frame.select(*columns).collect()]


def run(
    spark, lake: Lake, roster: dict, since: date, until: date, top: int, today: date | None = None
) -> str:
    """보고서를 만든다. today는 골드와 태그 사본을 찾는 마지막 날이다(없으면 어제)."""
    today = today or yesterday()
    gold, copied = latest(lake, INTEREST, today), latest(lake, HASHTAGS, today)
    if gold is None or copied is None:
        raise SystemExit("골드의 관심 표나 태그 사본이 없습니다.")
    tags, names = post_tags(lake, copied)
    found = interest_tags(spark, lake, gold, roster, names, top)
    wanted = days_between(since, until)
    days = [day for day in wanted if lake.has(SERVED, day)]
    served = served_rows(spark, lake, days, roster)
    totals, reasons = score_served(roster, served, tags)

    parts = [
        "# 추천 피드 채점",
        f"명단 {len(roster)}명, 추천 기록 {since}~{until}, 관심 골드 {gold}, 태그 사본 {copied}",
    ]
    if missing := [str(day) for day in wanted if day not in days]:
        parts.append(f"추천 기록이 없는 날: {', '.join(missing)}")
    parts += [
        f"## 관심사를 찾은 회원 (상위 {top}개 태그)",
        table(
            ("유형", "관심사를 찾은 회원"),
            [(name, ratio(*n)) for name, n in score_found(roster, found).items()],
        ),
        "## 추천 결과",
    ]
    if not totals:
        parts.append("명단 회원의 추천 기록이 없어 잴 수 없습니다.")
        return "\n\n".join(parts)
    head = (
        "관심 반영",
        "유형",
        "추천받은 회원",
        "추천에 뜬 관심 글",
        "관심 글이 하나도 안 뜬 회원",
        "한 태그로 쏠린 목록",
    )
    rows = [
        (
            on,
            name,
            f"{t.members}/{t.all_members}",
            ratio(t.hits, t.posts),
            ratio(t.missed, t.members),
            ratio(t.crowded, t.lists),
        )
        for (on, name), t in totals.items()
    ]
    by_reason = [
        (on, name, REASONS.get(source, "알 수 없음"), ratio(*n))
        for (on, name, source), n in reasons.items()
    ]
    untagged = sum(row.post_id not in tags for row in served)
    parts += [
        table(head, rows),
        "## 추천된 이유별",
        table(("관심 반영", "유형", "추천된 이유", "관심 글"), by_reason),
        f"태그 사본에 태그가 없는 추천 기록: {ratio(untagged, len(served))}",
    ]
    return "\n\n".join(parts)


def main() -> None:
    parser = ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--roster", required=True, help="정답 명단 CSV")
    # --from은 run_batch.sh가 하루씩 나눠 실행하는 인자라 쓰지 않는다.
    parser.add_argument("--since", type=date.fromisoformat, help="추천 기록의 첫 날(한국 시간)")
    parser.add_argument("--until", type=date.fromisoformat, help="마지막 날. 없으면 어제")
    parser.add_argument("--top", type=int, default=TOP, help="관심 태그를 몇 개까지 볼지")
    parser.add_argument("--out", type=Path, help="보고서를 저장할 파일")
    args = parser.parse_args()
    until = args.until or yesterday()
    since = args.since or until - timedelta(days=DAYS - 1)
    if since > until:
        raise SystemExit("--since가 --until보다 뒤입니다.")
    roster = read_roster(args.roster)
    spark = session("tmi-feed-score-check")
    report = run(spark, Lake(spark, os.environ["LAKE_DIR"]), roster, since, until, args.top)
    print(report)
    if args.out:
        args.out.write_text(report + "\n", encoding="utf-8")
    spark.stop()


if __name__ == "__main__":
    main()
