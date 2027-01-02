"""clean의 값이 맞는지 보는 품질 규칙(P1)이다. lake_daily.py가 부른다.

행을 빼거나 고치지 않고 clean/value_issues에 표시만 한다. 결과가 나빠도 분석 표는 만든다.
"""

from collections import Counter
from collections.abc import Callable, Iterable
from datetime import date, datetime, timedelta
from functools import reduce
from statistics import median

from lake import CLEAN, TABLES, Lake
from sqlalchemy import bindparam, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError

ISSUES = f"{CLEAN}/value_issues"
ISSUE_SCHEMA = (
    "table_name STRING, row_key STRING, column_name STRING, rule_id STRING, source_value STRING"
)
MIN_DAILY = 100  # 하루에 이보다 적게 오는 토픽은 조금만 달라도 몇 배가 되므로 견주지 않는다.
MIN_DAYS = 3
SERVED_BEFORE = 1  # 자정 전에 내보낸 광고를 자정 뒤에 볼 수 있다.

SURFACE = ("home_recommended", "home_latest", "home_following", "post_detail")
STATUS = ("active", "hidden", "deleted")
EXIT = ("scroll", "navigate", "hidden", "removed")
DEVICE = ("mobile", "desktop")
# 코드 열에 올 수 있는 값. contracts/events와 신고 화면, DB의 제약을 따른다.
CODES: dict[str, dict[str, tuple[str, ...]]] = {
    "post_exposures": {
        "content_type": ("text", "image", "video"),
        "surface": SURFACE,
        "exit_reason": EXIT,
        "device": DEVICE,
    },
    "post_views": {"device": DEVICE},
    "video_watches": {"surface": SURFACE, "device": DEVICE},
    "searches": {"search_scope": ("all", "posts", "users", "tags")},
    "search_refinements": {
        "search_scope": ("all", "posts", "users", "tags"),
        "sort": ("latest", "popular"),
        "change": ("scope", "sort"),
    },
    "search_clicks": {
        "search_scope": ("all", "posts", "users", "tags"),
        "sort": ("latest", "popular"),
        "object_type": ("post", "user", "tag"),
        "device": DEVICE,
    },
    "ad_events": {
        "placement": ("feed", "search", "tag"),
        "match_reason": ("interest", "general", "context"),
        "surface": SURFACE,
        "exit_reason": EXIT,
        "device": DEVICE,
    },
    "feed_served": {"candidate_source": ("popular", "following", "discovery", "repost")},
    "post_changes": {"post_status": STATUS},
    "comment_changes": {"comment_status": STATUS},
    "safety_events": {
        "target_type": ("post", "comment", "user"),
        "reason_code": ("spam", "abuse", "hate", "sexual", "privacy", "etc"),
        "action_type": ("warn", "hide", "restore", "suspend", "unsuspend", "dismiss"),
    },
}
# 한 행만 보고 아는 것: (규칙, 표, 열, 문제인 조건)
MARKS = [
    (
        "DQ-V03",
        table,
        column,
        f"{column} NOT IN ({', '.join(repr(value) for value in allowed)})",
    )
    for table, columns in CODES.items()
    for column, allowed in columns.items()
] + [
    ("DQ-V04", table, column, f"{column} > visible_ms")
    for table in ("post_exposures", "ad_events")
    for column in ("max_continuous_ms", "primary_ms")
]
MARKS += [
    ("DQ-V05", "video_watches", "covered_ms", "covered_ms > duration_ms"),
    ("DQ-T02", "events", "occurred_at", "occurred_at > received_at"),
    ("DQ-T03", "events", "occurred_at", "occurred_at < received_at - INTERVAL 1 DAY"),
]
# DB에 있어야 하는 번호: (규칙, DB의 표, clean의 표, 열)
REFERENCES = [
    ("DQ-R02", "tmi.posts", "comment_changes", "post_id"),
    ("DQ-R02", "tmi.comments", "comment_changes", "parent_id"),
    ("DQ-R03", "tmi_ads.ad_creatives", "ad_events", "creative_id"),
    ("DQ-R03", "tmi_ads.ad_campaigns", "ad_events", "campaign_id"),
    *(
        ("DQ-R04", "tmi.users", table, column)
        for table, (_, columns) in TABLES.items()
        for column in ("user_id", "target_user_id", "author_id")
        if any(name.removeprefix("p.").split(" AS ")[-1] == column for name in columns)
    ),
    ("DQ-R05", "tmi.search_keywords", "searches", "keyword_id"),
    ("DQ-R05", "tmi.search_keywords", "search_refinements", "keyword_id"),
]


def missing_in_db(engine: Engine, table: str, ids: Iterable[int]) -> set[int]:
    """DB에 없는 번호. table은 DB 이름까지 적는다."""
    wanted = sorted(set(ids))
    query = text(f"SELECT id FROM {table} WHERE id IN :ids").bindparams(
        bindparam("ids", expanding=True)
    )
    found: set[int] = set()
    with engine.connect() as db:
        for first in range(0, len(wanted), 1000):
            found |= set(db.scalars(query, {"ids": wanted[first : first + 1000]}))
    return set(wanted) - found


def tried(rule: str, measure: Callable, *args):
    """DB 권한이 없거나 조회가 실패하면 None. 이 검사들 때문에 분석 표를 막지 않는다."""
    try:
        return measure(*args)
    except SQLAlchemyError as error:
        reason = str(getattr(error, "orig", None) or type(error).__name__)
        print(f"{rule}을 재지 못했습니다: {reason[:200]}")
        return None


def surprise(before: Iterable[int], today: int) -> float | None:
    """앞선 날들의 가운데 값과 몇 배 다른지. 늘어도 줄어도 1보다 크다. 견줄 날이 적으면 None."""
    past = list(before)
    if len(past) < MIN_DAYS or (usual := median(past)) < MIN_DAILY:
        return None
    return max(usual, today) / max(min(usual, today), 1)


def volume(sizes: dict[tuple[date, str], int], day: date) -> float | None:
    """토픽마다 최근 7일과 견준 것 중 가장 크게 다른 값. sizes는 (받은 날, 토픽)의 행 수다."""
    week = [day - timedelta(days=back) for back in range(1, 8)]
    saved = [past for past in week if any(found == past for found, _ in sizes)]
    found = [
        surprise((sizes.get((past, topic), 0) for past in saved), sizes.get((day, topic), 0))
        for topic in {topic for _, topic in sizes}
    ]
    return max((value for value in found if value is not None), default=None)


def deleted_before_made(engine: Engine, start: datetime, end: datetime) -> int:
    span = {"start": start.replace(tzinfo=None), "end": end.replace(tzinfo=None)}
    query = "SELECT COUNT(*) FROM tmi.{} WHERE created_at >= :start AND created_at < :end "
    with engine.connect() as db:
        return sum(
            db.scalar(text(query.format(table) + "AND deleted_at < created_at"), span)
            for table in ("posts", "comments")
        )


def changed_status(engine: Engine, last: dict[int, str], until: datetime) -> dict[int, str]:
    """마지막 이벤트와 DB의 상태가 다른 글 → 이벤트의 상태.

    until 뒤에 고친 글은 그 이벤트를 아직 읽지 않았으므로 뺀다.
    """
    query = text(
        "SELECT id, status FROM tmi.posts WHERE id IN :ids AND updated_at < :until"
    ).bindparams(bindparam("ids", expanding=True))
    ids, wrong = sorted(last), {}
    with engine.connect() as db:
        for first in range(0, len(ids), 1000):
            chosen = {"ids": ids[first : first + 1000], "until": until.replace(tzinfo=None)}
            wrong |= {
                row.id: last[row.id]
                for row in db.execute(query, chosen)
                if row.status != last[row.id]
            }
    return wrong


# ---- Spark ----


def marked(lake: Lake, day: date):
    """한 행만 보고 아는 문제들."""
    frames = [
        lake.read(f"{CLEAN}/{table}", [day])
        .where(condition)
        .selectExpr(
            f"'{table}' AS table_name",
            "event_id AS row_key",
            f"'{column}' AS column_name",
            f"'{rule}' AS rule_id",
            f"CAST({column} AS STRING) AS source_value",
        )
        for rule, table, column, condition in MARKS
    ]
    return reduce(lambda left, right: left.unionByName(right), frames)


def not_served(lake: Lake, day: date):
    """내보낸 기록이 없는 광고 노출과 클릭. (문제 행, 견준 행 수)를 준다."""
    near = [day - timedelta(days=back) for back in range(SERVED_BEFORE + 1)]
    ads = lake.read(f"{CLEAN}/ad_events", near)
    served = ads.where("event_type = 'ad.served'").select("impression_id")
    shown = lake.read(f"{CLEAN}/ad_events", [day]).where(
        "event_type IN ('ad.exposed', 'ad.clicked')"
    )
    lost = shown.join(served, "impression_id", "left_anti").selectExpr(
        "'ad_events' AS table_name",
        "event_id AS row_key",
        "'impression_id' AS column_name",
        "'DQ-S07' AS rule_id",
        "impression_id AS source_value",
    )
    return lost, shown.count()


def numbers(lake: Lake, day: date) -> dict[tuple[str, str], set[int]]:
    """(표, 열)마다 그날 나온 번호."""
    wanted = dict.fromkeys((table, column) for _, _, table, column in REFERENCES)
    frames = [
        lake.read(f"{CLEAN}/{table}", [day])
        .where(f"{column} IS NOT NULL")
        .selectExpr(f"'{table}' AS name", f"'{column}' AS place", f"{column} AS id")
        for table, column in wanted
    ]
    found: dict[tuple[str, str], set[int]] = {key: set() for key in wanted}
    for row in reduce(lambda left, right: left.unionByName(right), frames).distinct().collect():
        found[row.name, row.place].add(row.id)
    return found


def last_status(lake: Lake, day: date, days: list[date]) -> dict[int, str]:
    """그날 바뀐 글마다 days에서 마지막으로 온 상태."""
    from pyspark.sql import functions as F

    changes = lake.read(f"{CLEAN}/post_changes", days)
    today = changes.where(F.col("dt") == F.lit(day)).select("post_id").distinct()
    rows = changes.join(today, "post_id").groupBy("post_id")
    return {
        row.post_id: row.status
        for row in rows.agg(F.max_by("post_status", "event_seq").alias("status")).collect()
    }


def check(
    spark, lake: Lake, engine: Engine, day: date, span: tuple[datetime, datetime], absent: set[int]
) -> dict[str, float | None]:
    """문제를 value_issues에 쓰고 규칙마다 잰 값을 준다. absent는 DB에 없는 글(DQ-R01)이다."""
    start, end = span
    rows = [("post_exposures", str(post), "post_id", "DQ-R01", str(post)) for post in absent]
    ids, failed = numbers(lake, day), set()
    for rule, table, name, column in REFERENCES:
        gone = tried(rule, missing_in_db, engine, table, ids[name, column])
        if gone is None:
            failed.add(rule)
        else:
            rows += [(name, str(number), column, rule, str(number)) for number in gone]

    after = day + timedelta(days=1)
    more = lake.has(f"{CLEAN}/post_changes", after)
    # 자정 직전에 바뀐 글의 이벤트는 다음 날 폴더에 있다.
    until = (end + timedelta(days=1) if more else end) - timedelta(minutes=10)
    last = last_status(lake, day, [day, after])
    wrong = tried("DQ-S04", changed_status, engine, last, until)
    rows += [
        ("post_changes", str(post), "post_status", "DQ-S04", status)
        for post, status in (wrong or {}).items()
    ]

    lost, shown = not_served(lake, day)
    issues = marked(lake, day).unionByName(lost)
    issues = issues.unionByName(spark.createDataFrame(rows, ISSUE_SCHEMA))
    lake.write(issues, ISSUES, day)
    found = Counter(
        {
            row.rule_id: row["count"]
            for row in lake.read(ISSUES, [day]).groupBy("rule_id").count().collect()
        }
    )
    rules = {rule for rule, *_ in MARKS + REFERENCES}
    return {rule: None if rule in failed else found[rule] for rule in rules} | {
        "DQ-S04": None if wrong is None else len(wrong),
        "DQ-S07": found["DQ-S07"] / max(shown, 1),
        "DQ-T04": tried("DQ-T04", deleted_before_made, engine, start, end),
    }
