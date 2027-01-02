"""데이터 레이크의 표 정의. raw(브론즈)는 받은 그대로, clean(실버)은 표준화하고 중복을 뺀 것이다.

이름과 규칙은 docs/data의 초안을 따른다. 이벤트 종류와 필수 값은 contracts/events와 같아야 한다.
"""

import os
from collections.abc import Callable, Iterable
from datetime import date, timedelta

from daily import asked_day, batch, show, utcnow, yesterday

RAW_ROOT = "raw"
RAW = f"{RAW_ROOT}/events"
CLEAN = "clean"
MART = "mart"
AI = "ai"
TOPICS = (
    "tmi.activity.recorded.v1",
    "tmi.posts.changed.v1",
    "tmi.comments.changed.v1",
    "tmi.ops.recorded.v1",
)
KEEP_DAYS = {"raw": 30, "clean": 180, "mart": 365}  # 기획서 DE02
# 화면이 보내는 이벤트와 서버가 바로 보내는 이벤트. 나머지는 Outbox를 거쳐 순번(event_seq)이 있다.
BROWSER = (
    "post.exposed", "post.viewed", "video.watched",
    "ad.viewed", "ad.exposed", "ad.clicked", "search.result_clicked",
)
SERVER = (
    "search.completed", "search.refined", "search.served", "ad.served", "ad.hidden", "feed.served",
    "post.not_interested", "post.interest_restored",
)

EXPOSED = "nth visible_ms max_continuous_ms primary_ms max_ratio surface exit_reason".split()
POST = "post_id author_id status version tags created_at updated_at".split()
COMMENT = "comment_id post_id author_id status version created_at updated_at".split()
AD = "impression_id creative_id campaign_id".split()
CHANGES = ("captured", "created", "updated", "hidden", "restored", "deleted")
# (이벤트, 버전)마다 비어 있으면 안 되는 payload 값. 여기에 없는 이벤트는 처음 보는 것으로 제외한다.
KNOWN: dict[tuple[str, int], list[str]] = {
    ("post.exposed", 1): ["impression_id", "post_id", "content_type", *EXPOSED],
    ("post.viewed", 1): ["impression_id", "post_id"],
    ("video.watched", 1): (
        "impression_id post_id surface duration_ms watched_ms covered_ms max_progress_pct "
        "play_count pause_count seek_count replay_count autoplay completed"
    ).split(),
    ("search.completed", 1): "search_id keyword_id scope result_count latency_ms".split(),
    ("search.refined", 1): "search_id keyword_id scope result_count latency_ms change sort".split(),
    ("search.served", 1): ["search_id", "scope", "sort", "rank_basis", "first_position", "post_ids"],
    ("search.result_clicked", 1): "search_id scope sort object_type object_id rank".split(),
    ("ad.served", 1): [*AD, "placement"],
    ("ad.viewed", 1): [*AD, "visible_ms"],
    ("ad.exposed", 1): [*AD, *EXPOSED],
    ("ad.clicked", 1): AD,
    ("ad.hidden", 1): ["user_id", "creative_id"],
    ("feed.served", 1): (
        "feed_request_id ranker_version first_position post_ids candidate_sources"
    ).split(),
    ("post.not_interested", 1): ["user_id", "post_id"],
    ("post.interest_restored", 1): ["user_id", "post_id"],
    **{
        (f"{kind}.{change}", 1): ["user_id", "post_id"]
        for kind in ("like", "bookmark", "repost")
        for change in ("added", "removed")
    },
    **{
        (f"follow.{change}", 1): ["follower_id", "followee_id"] for change in ("created", "removed")
    },
    **{(f"block.{change}", 1): ["blocker_id", "blocked_id"] for change in ("created", "removed")},
    **{(f"post.{change}", 2): POST for change in CHANGES},
    **{(f"comment.{change}", 2): COMMENT for change in CHANGES},
    ("account.created", 1): ["user_id"],
    ("account.nickname_changed", 1): ["user_id"],
    ("account.withdrawn", 1): ["user_id"],
    ("report.created", 1): "report_id reporter_id target_type target_id reason_code".split(),
    ("moderation.action_applied", 1): ["action_id", "type", "target_id"],
    ("moderation.appealed", 1): ["appeal_id", "action_id", "user_id"],
}


def required(kind: str, version: int) -> list[str]:
    """그 이벤트에서 비어 있으면 안 되는 열. payload의 열은 p.으로 시작한다."""
    common = ["event_id", "occurred_at", "aggregate_type", "aggregate_id"]
    if kind in BROWSER:
        common += ["session_id", "device"]
    elif kind not in SERVER:
        common += ["event_seq"]
    return common + [f"p.{name}" for name in KNOWN[kind, version]]


PAYLOAD = {
    "BIGINT": (
        "user_id post_id author_id comment_id parent_id keyword_id creative_id campaign_id "
        "follower_id followee_id blocker_id blocked_id report_id reporter_id target_id action_id "
        "appeal_id object_id"
    ),
    "INT": (
        "position nth visible_ms max_continuous_ms primary_ms duration_ms watched_ms covered_ms "
        "max_progress_pct play_count pause_count seek_count replay_count result_count latency_ms "
        "version rank slot_index first_position"
    ),
    "STRING": (
        "impression_id content_type surface exit_reason search_id scope placement status title "
        "content target_type reason_code type change sort object_type match_reason "
        "feed_request_id ranker_version from_impression_id rank_basis"
    ),
    "DOUBLE": "max_ratio",
    "BOOLEAN": "autoplay completed is_personalized",
    "TIMESTAMP": "created_at updated_at started_at",
    "ARRAY<STRING>": "tags candidate_sources",
    "ARRAY<BIGINT>": "post_ids",
}
PAYLOAD_SCHEMA = ", ".join(
    f"{name}: {kind}" for kind, names in PAYLOAD.items() for name in names.split()
)
EVENT_SCHEMA = (
    "event_id STRING, event_seq BIGINT, event_type STRING, schema_version INT, "
    "occurred_at TIMESTAMP, received_at TIMESTAMP, session_id STRING, device STRING, "
    f"aggregate_type STRING, aggregate_id BIGINT, payload STRUCT<{PAYLOAD_SCHEMA}>"
)

EVENTS = (
    "event_id event_type occurred_at schema_version event_seq received_at session_id device "
    "aggregate_type aggregate_id is_simulated"
).split() + [
    "topic AS source_topic",
    "partition AS source_partition",
    "offset AS source_offset",
]
SEEN = ["event_id", "occurred_at", "session_id", "device", "p.user_id"]
ON_SCREEN = [
    "p.visible_ms",
    "p.max_continuous_ms",
    "p.primary_ms",
    "CAST(p.max_ratio AS DECIMAL(5,4)) AS max_visible_ratio",
    "p.exit_reason",
]
OUTBOX = ["event_id", "event_type", "occurred_at", "event_seq"]
# 표마다 (받는 이벤트, 열). p는 payload다.
TABLES: dict[str, tuple[tuple[str, ...], list[str]]] = {
    "post_exposures": (
        ("post.exposed",),
        SEEN
        + ["p.impression_id", "p.post_id", "p.content_type", "p.surface"]
        + ["p.position AS feed_position", "p.nth AS exposure_nth"]
        + ON_SCREEN
        + ["p.feed_request_id", "p.started_at AS exposed_at"],
    ),
    # 이벤트 하나가 추천 피드 한 쪽이다. 글마다 한 행으로 펼친다.
    "feed_served": (
        ("feed.served",),
        ["event_id", "occurred_at", "p.user_id", "p.feed_request_id", "p.ranker_version"]
        + [
            "inline(transform(p.post_ids, (post, i) -> struct(post, p.first_position + i, "
            "get(p.candidate_sources, i)))) AS (post_id, served_position, candidate_source)"
        ],
    ),
    "post_views": (("post.viewed",), SEEN + ["p.impression_id", "p.post_id", "p.from_impression_id"]),
    "video_watches": (
        ("video.watched",),
        SEEN
        + ["p.impression_id", "p.post_id", "p.surface", "p.duration_ms", "p.watched_ms"]
        + ["p.covered_ms", "p.max_progress_pct", "p.play_count", "p.pause_count"]
        + ["p.seek_count", "p.replay_count", "p.autoplay AS is_autoplay"]
        + ["p.completed AS is_completed"],
    ),
    "searches": (
        ("search.completed",),
        ["p.search_id", "event_id", "occurred_at", "p.user_id", "p.keyword_id"]
        + ["p.scope AS search_scope", "p.result_count", "p.result_count = 0 AS is_zero_result"]
        + ["p.latency_ms"],
    ),
    # 첫 검색은 search_id당 하나, 탭 전환과 클릭은 같은 검색에서 여러 번 가능하다.
    "search_refinements": (
        ("search.refined",),
        ["event_id", "occurred_at", "p.user_id", "p.search_id", "p.keyword_id"]
        + ["p.scope AS search_scope", "p.sort", "p.change", "p.result_count", "p.latency_ms"],
    ),
    "search_results": (
        ("search.served",),
        ["event_id", "occurred_at", "p.search_id", "p.scope AS search_scope", "p.sort"]
        + ["p.rank_basis", "p.first_position"]
        + [
            (
                "inline(transform(p.post_ids, (post, i) -> struct(post, p.first_position + i))) "
                "AS (post_id, rank)"
            )
        ],
    ),
    "search_clicks": (
        ("search.result_clicked",),
        [*SEEN, "p.search_id", "p.scope AS search_scope", "p.sort", "p.object_type"]
        + ["p.object_id", "p.rank"],
    ),
    "ad_events": (
        ("ad.served", "ad.viewed", "ad.exposed", "ad.clicked", "ad.hidden"),
        ["event_type", *SEEN, "p.impression_id", "p.creative_id", "p.campaign_id", "p.placement"]
        + ["p.surface", "p.position AS feed_position", "p.nth AS exposure_nth"]
        + ON_SCREEN
        + ["p.slot_index", "p.match_reason", "p.is_personalized"],
    ),
    "reactions": (
        ("like.added", "like.removed", "bookmark.added", "bookmark.removed")
        + ("repost.added", "repost.removed"),
        ["event_id", "event_seq", "occurred_at"]
        + ["split(event_type, '[.]')[0] AS reaction_type"]
        + ["event_type LIKE '%.added' AS is_added", "p.user_id", "p.post_id", "p.impression_id"],
    ),
    "post_feedback": (
        ("post.not_interested", "post.interest_restored"),
        ["event_id", "occurred_at", "event_type = 'post.not_interested' AS is_not_interested"]
        + ["p.user_id", "p.post_id", "p.impression_id"],
    ),
    "relations": (
        ("follow.created", "follow.removed", "block.created", "block.removed"),
        ["event_id", "event_seq", "occurred_at"]
        + ["split(event_type, '[.]')[0] AS relation_type"]
        + ["event_type LIKE '%.created' AS is_added"]
        + ["coalesce(p.follower_id, p.blocker_id) AS user_id"]
        + ["coalesce(p.followee_id, p.blocked_id) AS target_user_id"],
    ),
    "post_changes": (
        tuple(f"post.{change}" for change in CHANGES),
        [*OUTBOX, "event_type = 'post.captured' AS is_captured", "p.post_id", "p.author_id"]
        + ["p.status AS post_status", "p.version AS content_version"]
        + ["length(p.title) AS title_length", "length(p.content) AS content_length"]
        + ["size(p.tags) AS tag_count"]
        + ["p.created_at AS post_created_at", "p.updated_at AS post_updated_at"],
    ),
    "post_change_tags": (
        tuple(f"post.{change}" for change in CHANGES),
        ["event_id", "p.post_id"]
        + ["explode(array_distinct(transform(p.tags, t -> lower(trim(t))))) AS tag_name"],
    ),
    "comment_changes": (
        tuple(f"comment.{change}" for change in CHANGES),
        [*OUTBOX, "event_type = 'comment.captured' AS is_captured", "p.comment_id", "p.post_id"]
        + ["p.parent_id", "p.author_id", "p.status AS comment_status"]
        + ["p.version AS content_version", "length(p.content) AS content_length"]
        + ["p.created_at AS comment_created_at", "p.updated_at AS comment_updated_at"]
        + ["p.impression_id"],
    ),
    "account_events": (
        ("account.created", "account.nickname_changed", "account.withdrawn"),
        [*OUTBOX, "p.user_id"],
    ),
    "safety_events": (
        ("report.created", "moderation.action_applied", "moderation.appealed"),
        [*OUTBOX, "p.report_id", "p.action_id", "p.appeal_id"]
        + ["coalesce(p.reporter_id, p.user_id) AS user_id", "p.target_type", "p.target_id"]
        + ["p.reason_code", "p.type AS action_type"],
    ),
}


class Lake:
    """HDFS의 폴더. 하루에 폴더 하나(dt=날짜)이고 다 쓴 폴더에만 _SUCCESS가 있다."""

    def __init__(self, spark, root: str):
        self.spark, self.root = spark, root.rstrip("/")
        self.hadoop = spark._jvm.org.apache.hadoop.fs
        conf = spark._jsc.hadoopConfiguration()
        self.fs = self.hadoop.Path(self.path(CLEAN)).getFileSystem(conf)

    def path(self, table: str, day: date | None = None) -> str:
        return f"{self.root}/{table}" + (f"/dt={day}" if day else "")

    def has(self, table: str, day: date) -> bool:
        return self.fs.exists(self.hadoop.Path(self.path(table, day) + "/_SUCCESS"))

    def write(self, frame, table: str, day: date | None, *by: str) -> None:
        """day가 없으면 날짜로 나누지 않는 표(dim_)를 통째로 바꾼다."""
        frame.coalesce(1).write.mode("overwrite").partitionBy(*by).parquet(self.path(table, day))

    def read(self, table: str, days: Iterable[date], merge: bool = False):
        """다 쓴 날만 읽고 dt 열을 붙인다. merge면 나중에 더한 열이 없는 날은 비워서 읽는다."""
        paths = [self.path(table, day) for day in days if self.has(table, day)]
        reader = self.spark.read.option("basePath", self.path(table))
        return reader.option("mergeSchema", merge).parquet(*paths)

    def prune(self, table: str, day: date) -> list[date]:
        """보존 기간이 지난 날의 폴더만 지운다."""
        limit = day - timedelta(days=KEEP_DAYS[table.split("/")[0]])
        old = []
        for item in self.fs.globStatus(self.hadoop.Path(self.path(table) + "/dt=*")) or []:
            saved = date.fromisoformat(item.getPath().getName().removeprefix("dt="))
            if saved <= limit:
                self.fs.delete(item.getPath(), True)
                old.append(saved)
        return old


def run_days(doc: str, job: str, app: str, run_day: Callable) -> None:
    """run_day(spark, lake, engine, day)가 주는 (날, {표: 행 수})를 기록하는 하루 배치."""
    day = asked_day(doc) or yesterday()
    with batch(job, day, f"{app} {day}") as (run, spark, engine):
        started = utcnow()
        for past, made in run_day(spark, Lake(spark, os.environ["LAKE_DIR"]), engine, day):
            run["rows"] += sum(made.values())
            show(past, made)
        print(f"{(utcnow() - started).seconds}초 걸렸습니다.")
