"""관리자 통계 화면의 시간별 이용 집계. Spark Structured Streaming으로 항상 켜 둔다.

- Kafka의 행동 토픽을 읽어 1분마다 지금 시간의 값을 고쳐 쓴다.
- activity_hourly: active_users(그 시간에 활동한 회원), sessions(그 시간의 방문),
  feed_views(피드에서 글이 보인 횟수), dau(한국 시간 0시부터 그 시간까지 활동한 회원),
  active_5m(가장 최근에 끝난 5분의 활동 회원)
- search_hourly: 검색어별 검색 수, 검색한 회원 수, 결과가 없던 검색 수
- aggregation_freshness: 화면 위쪽의 '마지막 집계 시각'
- 값은 잠정(is_provisional)이다. WAU, MAU, 재방문은 하루 배치가 맡는다.
- 실행 방법과 기준은 USAGE_HOURLY.md에 있다.
"""

import os
from datetime import UTC, datetime, timedelta

from daily import FAKE_IDS, SERVED, fake
from post_surge import kafka_options
from search_metrics import report_usage
from sqlalchemy import DateTime, bindparam, create_engine, text
from sqlalchemy.engine import Connection, Engine

JOB = "usage_hourly"
GROUP = "tmi-spark-usage"
CHECKPOINT = "usage-hourly-v5"  # 세는 방식을 바꾸면 번호를 올린다.
FEED = "feed_views"
METRICS = ("active_users", "sessions", "dau", FEED)
SEARCH = "search"
RECENT = "active_5m"
BEAT = timedelta(minutes=1)
FIVE = timedelta(minutes=5)

SAVE_ACTIVITY = text(
    "REPLACE INTO tmi_admin.activity_hourly "
    "(bucket_start, metric, dimension, value, is_provisional, computed_at) "
    "VALUES (:bucket, :kind, 'all', :people, 1, :now)"
)
# 실제 클릭은 search_quality_hourly에 저장한다.
SAVE_SEARCH = text(
    "REPLACE INTO tmi_admin.search_hourly "
    "(bucket_start, keyword_id, searches, unique_searchers, zero_results, clicks, is_provisional) "
    "VALUES (:bucket, :item, :total, :people, :empty, 0, 1)"
)
SAVE_FRESHNESS = text(
    "REPLACE INTO tmi_admin.aggregation_freshness "
    "(pipeline, last_event_at, computed_at, lag_seconds) VALUES (:job, :last, :now, :lag)"
)
CHECKS = [
    text(f"SELECT 1 FROM tmi_admin.{table} LIMIT 1")
    for table in ("activity_hourly", "search_hourly", "aggregation_freshness")
]


# ---- 저장 ----


def save_provisional(db: Connection, rows: list[dict], *, search: bool) -> None:
    """재시작 후 Kafka를 다시 읽어도 같은 키의 확정값은 유지한다."""
    if not rows:
        return
    if search:
        query = (
            "SELECT bucket_start, keyword_id FROM tmi_admin.search_hourly "
            "WHERE (bucket_start, keyword_id) IN :keys AND is_provisional=0"
        )
        field, save_rows = "item", SAVE_SEARCH
    else:
        query = (
            "SELECT bucket_start, metric FROM tmi_admin.activity_hourly "
            "WHERE (bucket_start, metric) IN :keys AND dimension='all' AND is_provisional=0"
        )
        field, save_rows = "kind", SAVE_ACTIVITY
    if db.dialect.name in {"mysql", "mariadb"}:
        query += " FOR UPDATE"
    check = (
        text(query).bindparams(bindparam("keys", expanding=True)).columns(bucket_start=DateTime())
    )
    # 기존 SELECT·INSERT·DELETE 권한으로 한 묶음씩 확인하고 같은 트랜잭션에서 교체한다.
    for first in range(0, len(rows), 1000):
        batch = rows[first : first + 1000]
        keys = [(str(row["bucket"]), row[field]) for row in batch]
        final = set(db.execute(check, {"keys": keys}))
        pending = [row for row in batch if (row["bucket"], row[field]) not in final]
        if pending:
            db.execute(save_rows, pending)


def save(engine: Engine, rows: list[dict], now: datetime) -> datetime | None:
    """센 값을 저장하고 가장 늦은 기록의 시각을 돌려준다. 같은 시간은 행을 바꾼다."""
    counted = []
    for row in rows:
        # 하루 고유 회원은 마지막 기록이 있는 시간에 적는다. 지난 시간의 값은 그대로 남는다.
        bucket = row["last_at"] if row["kind"] == "dau" else row["bucket"]
        bucket = bucket.replace(minute=0, second=0, microsecond=0)
        # 피드 조회만 사람 수가 아니라 횟수다.
        people = row["total"] if row["kind"] == FEED else row["people"]
        counted.append(row | {"bucket": bucket, "people": people, "now": now})
    activity = [row for row in counted if row["kind"] in METRICS]
    search = [row for row in counted if row["kind"] == SEARCH]
    with engine.begin() as db:
        save_provisional(db, activity, search=False)
        save_provisional(db, search, search=True)
    return max((row["last_at"] for row in rows), default=None)


def last_five(now: datetime) -> datetime:
    """가장 최근에 끝난 5분의 시작. 방금 끝난 5분은 기록이 도착하도록 1분을 기다린다."""
    end = now - BEAT
    return end.replace(minute=end.minute // 5 * 5, second=0, microsecond=0) - FIVE


def save_recent(engine: Engine, seen: dict[datetime, int], since: datetime, now: datetime) -> None:
    """최근 5분 활동자. 아무도 없으면 0으로 바꾼다. 켜지기 전의 5분은 알 수 없어 건너뛴다."""
    five = last_five(now)
    for old in [start for start in seen if start < five]:
        del seen[old]
    if five < since and five not in seen:
        return
    row = {"bucket": five.replace(minute=0), "kind": RECENT, "people": seen.get(five, 0)}
    with engine.begin() as db:
        save_provisional(db, [row | {"now": now}], search=False)


def beat(engine: Engine, last: datetime | None, behind: bool, now: datetime) -> int | None:
    """작업이 살아 있음을 남긴다. 새 기록이 없는 밤에는 늦은 것이 아니므로 0초다."""
    lag = max(0, int((now - last).total_seconds())) if behind and last else 0
    with engine.begin() as db:
        db.execute(SAVE_FRESHNESS, {"job": JOB, "last": last, "now": now, "lag": lag})
    return None if behind and last is None else lag


def is_behind(progress: dict | None) -> bool:
    """Kafka에 아직 읽지 않은 기록이 있다."""
    sources = (progress or {}).get("sources") or [{}]
    return float((sources[0].get("metrics") or {}).get("maxOffsetsBehindLatest", 0)) > 0


# ---- Spark ----


def events_in(messages):
    """셀 수 있는 기록. 하루 뒤에 다시 세는 usage_daily.py도 같은 기준을 쓴다."""
    from pyspark.sql import functions as F

    schema = (
        "event_id STRING, event_type STRING, occurred_at TIMESTAMP, session_id STRING, "
        "payload STRUCT<user_id: BIGINT, keyword_id: BIGINT, result_count: BIGINT, surface: STRING>"
    )
    event = F.from_json(F.col("value").cast("string"), schema).alias("e")
    # 시계가 빠른 서버의 기록 하나가 기준 시각을 앞당기면 뒤의 정상 기록이 모두 버려진다.
    received = F.least("timestamp", F.current_timestamp())
    valid = messages.select(received.alias("received"), event).where(
        F.col("e.event_id").isNotNull()
        & ~F.expr(fake("e.session_id", "e.payload.user_id"))
        & (F.col("e.occurred_at") <= F.col("received") + F.expr("INTERVAL 1 MINUTE"))
    )
    return valid.select(
        "e.event_id",
        "e.event_type",
        F.col("e.occurred_at").alias("at"),
        "e.session_id",
        "e.payload.*",
    )


def places_of(events):
    """기록 하나를 세야 할 자리마다 하나씩 펼친다."""
    from pyspark.sql import functions as F

    hour = F.date_trunc("hour", F.col("at"))
    user = F.col("user_id").cast("string")
    acted = user.isNotNull() & ~F.col("event_type").isin(*SERVED)

    def place(when, kind, item, who, bucket=hour):
        return F.when(
            when,
            F.struct(
                F.lit(kind).alias("kind"),
                bucket.alias("bucket"),
                item.cast("bigint").alias("item"),
                who.alias("who"),
            ),
        )

    none = F.lit(0)
    # 서버의 검색 완료 기록에는 session_id가 없다. Gold와 같은 시험 회원 기준을 쓴다.
    searched = (
        (F.col("event_type") == "search.completed")
        & F.col("keyword_id").isNotNull()
        & (F.coalesce(F.col("user_id"), F.lit(0)) < FAKE_IDS)
    )
    in_feed = (F.col("event_type") == "post.exposed") & F.col("surface").startswith("home_")
    places = F.array_compact(
        F.array(
            place(acted, "active_users", none, user),
            place(F.col("session_id").isNotNull(), "sessions", none, F.col("session_id")),
            place(acted, "dau", none, user),
            place(in_feed, FEED, none, user),
            place(acted, RECENT, none, user, F.window("at", "5 minutes").start),
            place(searched, SEARCH, F.col("keyword_id"), user),
        )
    )
    return events.select("at", "result_count", F.explode(places).alias("p")).select(
        "at", "result_count", "p.*"
    )


def count(messages):
    """펼친 기록을 한꺼번에 센다."""
    from pyspark.sql import functions as F

    events = (
        events_in(messages)
        .withWatermark("at", "10 minutes")
        .dropDuplicatesWithinWatermark(["event_id"])
    )
    # 하루 구간으로 묶어야 지난 날의 값을 메모리에서 지운다. 한국 시간 0시는 UTC 15시다.
    day = F.window("at", "1 day", "1 day", "15 hours").alias("day")
    return (
        places_of(events)
        # dau는 하루에 한 자리다. 나머지는 시간이나 5분마다 나눈다.
        .withColumn("bucket", F.when(F.col("kind") != "dau", F.col("bucket")))
        .groupBy(day, "kind", "bucket", "item")
        .agg(
            F.count("*").alias("total"),
            F.approx_count_distinct("who", 0.02).alias("people"),
            F.count(F.when(F.col("result_count") == 0, 1)).alias("empty"),
            F.max("at").alias("last_at"),
        )
        .select(
            "kind",
            "item",
            "total",
            "people",
            "empty",
            F.date_format("bucket", "yyyy-MM-dd HH:mm:ss").alias("bucket"),
            F.date_format("last_at", "yyyy-MM-dd HH:mm:ss").alias("last_at"),
        )
    )


def main() -> None:
    from pyspark.sql import SparkSession

    engine = create_engine(os.environ["ANALYTICS_DATABASE_URL"], pool_pre_ping=True)
    with engine.connect() as db:
        for check in CHECKS:
            db.execute(check)
    spark = (
        SparkSession.builder.appName("tmi-usage-hourly")
        .config("spark.sql.session.timeZone", "UTC")
        .config("spark.sql.shuffle.partitions", "4")
        .getOrCreate()
    )
    spark.sparkContext.setLogLevel("WARN")
    checkpoint = f"{os.environ['CHECKPOINT_DIR']}/{CHECKPOINT}"
    state = {"last": None, "processed_at": None}
    seen: dict[datetime, int] = {}
    since = datetime.now(UTC).replace(tzinfo=None)

    def write(batch, number: int) -> None:
        # datetime으로 받으면 서버 시간대로 바뀐다. UTC 글자로 받아 그대로 쓴다.
        rows = [row.asDict() for row in batch.collect()]
        for row in rows:
            for name in ("bucket", "last_at"):
                row[name] = row[name] and datetime.fromisoformat(row[name])
        seen.update({row["bucket"]: row["people"] for row in rows if row["kind"] == RECENT})
        last = save(engine, rows, datetime.now(UTC).replace(tzinfo=None))
        state["last"] = max(filter(None, (state["last"], last)), default=None)
        if rows:
            state["processed_at"] = datetime.now(UTC).timestamp()
        print(f"batch {number}: rows {len(rows)}", flush=True)

    messages = spark.readStream.format("kafka").options(**kafka_options(os.environ, GROUP)).load()
    query = (
        count(messages)
        .writeStream.outputMode("update")
        .option("checkpointLocation", checkpoint)
        .trigger(processingTime="1 minute")
        .foreachBatch(write)
        .start()
    )
    ready, beaten = False, None
    while not query.awaitTermination(5):
        if not query.status["message"].startswith("Waiting"):
            continue
        now = datetime.now(UTC).replace(tzinfo=None)
        if beaten is None or now - beaten >= BEAT:
            progress = query.lastProgress
            behind = is_behind(progress)
            lag = beat(engine, state["last"], behind, now)
            report_usage(spark, checkpoint, progress, state["processed_at"], lag, now)
            if not behind:
                save_recent(engine, seen, since, now)
            beaten = now
        if not ready:
            ready = True
            print("ready", flush=True)


if __name__ == "__main__":
    main()
