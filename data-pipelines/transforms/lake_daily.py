"""Kafka의 하루치 이벤트를 HDFS에 저장하고 정리·검사한 뒤 분석 표를 만드는 Spark 배치다.

- raw/events: 받은 그대로. 폴더의 날짜는 Kafka가 받은 날이다(한국 시간).
- clean/*: 형식을 맞추고 중복과 잘못된 기록을 뺀 것. 날짜는 일어난 날이다.
- dq_check_runs: 품질 검사 결과. 중요한 검사가 실패하면 분석 표를 바꾸지 않는다.
- mart/*: 회원·글·이용 단위로 묶은 표(mart.py).
- 다시 실행해도 결과가 같다. 실행 방법과 기준은 LAKE_DAILY.md에 있다.
"""

import os
from argparse import ArgumentParser
from collections.abc import Iterable, Iterator
from contextlib import nullcontext
from datetime import date, datetime, timedelta
from functools import reduce
from typing import NamedTuple

import mart
import quality
from daily import bounds, fake, no_events, recorded, show, utcnow, yesterday
from lake import (
    CLEAN,
    EVENT_SCHEMA,
    EVENTS,
    KEEP_DAYS,
    KNOWN,
    MART,
    RAW,
    TABLES,
    TOPICS,
    Lake,
    required,
)
from members_daily import readable
from post_surge import kafka_options
from quality import missing_in_db
from sqlalchemy import bindparam, create_engine, text
from sqlalchemy.engine import Connection, Engine

JOB = "lake_daily"
GROUP = "tmi-spark-lake"
LAST_MINUTES = timedelta(minutes=10)
LATE_DAYS = 7  # 이보다 늦게 온 이벤트는 넣지 않는다. 발행기가 멈췄던 동안의 기록은 며칠 늦게 온다.
ALL = [CLEAN + "/" + name for name in ("events", *TABLES, "excluded_rows", "value_issues")]
KEYS = {
    "events": "event_id",
    "searches": "search_id",
    "post_change_tags": "event_id, tag_name",
    "feed_served": "event_id, post_id",
    "search_results": "event_id, rank",
}


class Check(NamedTuple):
    dataset: str
    rule: str
    threshold: float
    severity: str
    affects: str


# 번호는 품질 규칙 초안(docs/data)을 따른다. 저장하며 빠진 행을 찾는 DQ-C04와
# 갑자기 늘거나 준 날을 찾는 DQ-C05를 더했다. DQ-C05부터는 quality.py에서 잰다.
# 1분 집계가 빠뜨린 기록을 찾는 DQ-S08은 usage_daily.py가, U05·S05·S06·S09는 ad_mart.py가,
# U06·U07·C06·C07·R06·S10·S11·S12는 feed_daily.py가, T06은 feed_ranking.py가 잰다.
# U08·C08·S13은 search_daily.py가 검색 표를 쓰기 전에 잰다. U10·C10은 db_daily.py가 잰다.
# CR01~04는 creator_weekly.py가 작성자 주간 표를 쓰기 전에 잰다.
CHECKS = {
    "DQ-U01": Check("clean.events", "unique", 0.01, "warning", "views,sessions"),
    "DQ-U02": Check("clean.events", "unique", 0, "warning", "views,sessions"),
    "DQ-U03": Check("clean", "unique", 0, "critical", "views,sessions,searches"),
    "DQ-C01": Check("clean.events", "not_null", 0, "warning", "views,sessions"),
    "DQ-C02": Check("raw.events", "row_count_diff", 0, "warning", "views,sessions"),
    "DQ-C03": Check("raw.events", "row_count_diff", 1, "critical", "views,sessions"),
    "DQ-C04": Check("clean.events", "row_count_diff", 0, "critical", "views,sessions"),
    "DQ-V01": Check("raw.events", "schema", 0.001, "warning", "views,sessions"),
    "DQ-V02": Check("raw.events", "schema", 0, "warning", "views,sessions"),
    "DQ-V06": Check("clean.events", "schema", 0, "warning", "views,sessions"),
    "DQ-R01": Check("clean.post_exposures", "reference", 0.01, "warning", "views"),
    "DQ-S01": Check("clean.post_changes", "row_count_diff", 0.01, "warning", "posts_created"),
    "DQ-S02": Check("clean.comment_changes", "row_count_diff", 0.01, "warning", "comments"),
    "DQ-S03": Check("clean.account_events", "row_count_diff", 0, "warning", "signups,retention"),
    "DQ-T01": Check("clean.events", "freshness", 3600, "warning", "views,sessions"),
    "DQ-C05": Check("raw.events", "row_count_diff", 3, "warning", "views,sessions"),
    "DQ-V03": Check("clean", "schema", 0, "warning", "views,sessions"),
    "DQ-V04": Check("clean.post_exposures", "schema", 0, "warning", "views"),
    "DQ-V05": Check("clean.video_watches", "schema", 0, "warning", "views"),
    "DQ-R02": Check("clean.comment_changes", "reference", 0, "warning", "comments"),
    "DQ-R03": Check("clean.ad_events", "reference", 0, "warning", "ads"),
    "DQ-R04": Check("clean", "reference", 0, "warning", "sessions,retention"),
    "DQ-R05": Check("clean.searches", "reference", 0, "warning", "searches"),
    "DQ-R07": Check("search_quality_hourly", "reference", 0, "critical", "searches"),
    "DQ-U09": Check("search_quality_hourly", "unique", 0, "critical", "searches"),
    "DQ-C09": Check("search_quality_hourly", "row_count_diff", 0, "critical", "searches"),
    "DQ-S14": Check("search_quality_hourly", "consistency", 0, "critical", "searches"),
    "DQ-S04": Check("clean.post_changes", "consistency", 0, "warning", "posts_created"),
    "DQ-S07": Check("clean.ad_events", "consistency", 0.01, "warning", "ads"),
    "DQ-S08": Check("activity_hourly", "consistency", 0.01, "warning", "views,searches"),
    "DQ-U05": Check("mart.fact_ad_impression", "unique", 0, "critical", "ads"),
    "DQ-S05": Check("tmi_ads.ad_transactions", "consistency", 0, "critical", "ads"),
    "DQ-S06": Check("tmi_ads.ad_clicks", "consistency", 0, "warning", "ads"),
    "DQ-S09": Check("mart.fact_ad_impression", "consistency", 0, "critical", "ads"),
    "DQ-U06": Check("mart.fact_feed_impression", "unique", 0, "critical", "feed"),
    "DQ-U07": Check("mart.dim_post", "unique", 0, "critical", "feed"),
    "DQ-C06": Check("mart.fact_feed_impression", "row_count_diff", 0, "critical", "feed"),
    "DQ-C07": Check("mart.fact_feed_impression", "reference", 0.01, "warning", "feed"),
    "DQ-R06": Check("mart.fact_feed_impression", "reference", 0, "warning", "feed"),
    "DQ-S10": Check("mart.fact_feed_impression", "consistency", 0, "critical", "feed"),
    "DQ-S11": Check("mart.user_interest_daily", "consistency", 0, "warning", "feed"),
    "DQ-S12": Check("mart.fact_feed_impression", "not_null", 0.01, "warning", "feed"),
    "DQ-U08": Check("mart.fact_search", "unique", 0, "critical", "searches"),
    "DQ-C08": Check("mart.fact_search", "row_count_diff", 0, "critical", "searches"),
    "DQ-S13": Check("mart.fact_search", "consistency", 0.01, "warning", "searches"),
    "DQ-U10": Check("raw.db_posts", "unique", 0, "critical", "feed"),
    "DQ-C10": Check("clean.posts", "row_count_diff", 0, "critical", "feed"),
    "DQ-T06": Check("ai.feed_ranking", "freshness", 0, "critical", "feed"),
    "DQ-T02": Check("clean.events", "freshness", 0, "warning", "views,sessions"),
    "DQ-T03": Check("clean.events", "freshness", 0, "warning", "views,sessions"),
    "DQ-T04": Check("tmi.posts", "freshness", 0, "warning", "posts_created,comments"),
    "DQ-CR01": Check("mart.fact_creator_week", "unique", 0, "critical", "creator_growth"),
    "DQ-CR02": Check("mart.fact_creator_week", "row_count_diff", 0, "critical", "creator_growth"),
    "DQ-CR03": Check("mart.fact_creator_week", "reference", 0.01, "warning", "creator_growth"),
    "DQ-CR04": Check("mart.fact_creator_week", "consistency", 0, "warning", "creator_growth"),
}


def status_of(check_id: str, observed: float | None) -> str:
    if observed is None:  # 재지 못했다.
        return "error"
    return "pass" if passed(check_id, observed) else "fail"


def passed(check_id: str, observed: float) -> bool:
    check = CHECKS[check_id]
    if check_id == "DQ-C03":  # 이 검사만 기준보다 적으면 실패다.
        return observed >= check.threshold
    return observed <= check.threshold


def save_checks(
    engine: Engine | Connection, day: date, observed: dict[str, float | None]
) -> list[str]:
    """검색 관련 검사는 이력을 보존하고 나머지는 최신 결과만 남긴다. 실패한 중요 검사의 번호를 돌려준다."""
    now = utcnow()
    rules = [{"id": name, **CHECKS[name]._asdict()} for name in observed]
    runs = [
        {
            "id": name,
            "day": day,
            "status": status_of(name, value),
            "observed": value,
            "expected": CHECKS[name].threshold,
            "now": now,
        }
        for name, value in observed.items()
    ]
    replace = [name for name in observed if "searches" not in CHECKS[name].affects.split(",")]
    with engine.begin() if isinstance(engine, Engine) else nullcontext(engine) as db:
        db.execute(
            text(
                "REPLACE INTO tmi_admin.dq_checks "
                "(check_id, dataset, rule, threshold, severity, affects_metrics) "
                "VALUES (:id, :dataset, :rule, :threshold, :severity, :affects)"
            ),
            rules,
        )
        db.execute(
            text(
                "DELETE FROM tmi_admin.dq_check_runs WHERE partition_dt = :day AND check_id IN :ids"
            ).bindparams(bindparam("ids", expanding=True)),
            {"day": day, "ids": replace},
        )
        db.execute(
            text(
                "INSERT INTO tmi_admin.dq_check_runs "
                "(check_id, partition_dt, status, observed, expected, run_at) "
                "VALUES (:id, :day, :status, :observed, :expected, :now)"
            ),
            runs,
        )
    failed = [run["id"] for run in runs if run["status"] == "fail"]
    for name in failed:
        print(f"{day} {name} 실패: {observed[name]:g} (기준 {CHECKS[name].threshold:g})")
    return [name for name in failed if CHECKS[name].severity == "critical"]


def days_between(first: date, last: date) -> list[date]:
    return [first + timedelta(days=n) for n in range((last - first).days + 1)]


def with_raw(days: Iterable[date], last: date) -> list[date]:
    """원본이 지워진 날은 뺀다. 늦게 온 몇 건만으로 다시 만들면 있던 기록이 사라진다."""
    return sorted(day for day in days if day > last - timedelta(days=KEEP_DAYS["raw"]))


def created_in_db(engine: Engine, table: str, start: datetime, end: datetime) -> set[int]:
    """그 사이에 만든 번호. 광고의 반응을 모으는 글(ad)은 이벤트를 남기지 않아 뺀다."""
    start, end = start.replace(tzinfo=None), end.replace(tzinfo=None)
    query = f"SELECT id FROM tmi.{table} WHERE created_at >= :start AND created_at < :end"
    if table == "posts":
        query += " AND status <> 'ad'"
    with engine.connect() as db:
        return set(db.scalars(text(query), {"start": start, "end": end}))


# ---- Spark ----


def kst_day(column: str):
    from pyspark.sql import functions as F

    return F.to_date(F.col(column) + F.expr("INTERVAL 9 HOURS"))


def received(spark, day: date):
    """Kafka가 그날 받은 메시지를 바꾸지 않고 읽는다."""
    from pyspark.sql import functions as F

    options = kafka_options(os.environ, GROUP) | {
        "subscribe": ",".join(TOPICS),
        "includeHeaders": "true",
        # 끝은 자르지 않는다. 끝 시각을 주면 순서가 뒤바뀐 기록 앞에서 멈춘다.
        "startingTimestamp": str(int(bounds(day)[0].timestamp() * 1000)),
        "startingOffsetsByTimestampStrategy": "latest",
    }
    kind = F.expr("filter(headers, h -> h.key = 'event_type')[0].value").cast("string")
    return (
        spark.read.format("kafka")
        .options(**options)
        .load()
        .where(kst_day("timestamp") == F.lit(day))
        .select(
            "topic",
            "partition",
            "offset",
            F.col("timestamp").alias("kafka_timestamp"),
            F.col("key").cast("string").alias("message_key"),
            F.col("value").cast("string").alias("value_text"),
            F.current_timestamp().alias("ingested_at"),
            F.coalesce(kind, F.lit("unknown")).alias("event_type"),
        )
    )


def collect(spark, lake: Lake, day: date) -> list[date]:
    """그날과, 최근 며칠 중 아직 저장하지 못한 날을 저장한다. 새로 저장한 날을 돌려준다."""
    now = utcnow()
    saved = []
    for past in days_between(day - timedelta(days=LATE_DAYS), day):
        if readable(past, now) and (past == day or not lake.has(RAW, past)):
            messages = received(spark, past).cache()
            if not messages.isEmpty():
                lake.write(messages, RAW, past, "event_type")
                saved.append(past)
            messages.unpersist()
    if day not in saved:
        if readable(day, now) or not lake.has(RAW, day):
            raise no_events(day)
        saved.append(day)
    return saved


def judged(raw, newest: date):
    """행마다 넣지 않을 이유(rule_id)를 붙인다. 넣을 행은 비어 있다."""
    from pyspark.sql import Window
    from pyspark.sql import functions as F

    options = {"columnNameOfCorruptRecord": "broken"}
    parsed = F.from_json("value_text", EVENT_SCHEMA + ", broken STRING", options)
    events = raw.select(
        "topic", "partition", "offset", F.col("dt").alias("raw_dt"), parsed.alias("e")
    ).select("topic", "partition", "offset", "raw_dt", "e.*")
    events = events.withColumnRenamed("payload", "p").withColumn("dt", kst_day("occurred_at"))
    known = " OR ".join(
        f"(event_type = '{kind}' AND schema_version = {version})" for kind, version in KNOWN
    )
    empty = " OR ".join(
        f"(event_type = '{kind}' AND "
        f"({' OR '.join(f'{name} IS NULL' for name in required(kind, version))}))"
        for kind, version in KNOWN
    )
    first = F.expr(
        "CASE WHEN broken IS NOT NULL OR (event_id IS NULL AND event_type IS NULL) THEN 'DQ-V01' "
        f"WHEN NOT coalesce({known}, false) THEN 'DQ-V02' WHEN {empty} THEN 'DQ-C01' "
        f"WHEN dt > DATE'{newest}' THEN 'DQ-T02' "
        f"WHEN dt < date_sub(raw_dt, {LATE_DAYS}) THEN 'DQ-T03' END"
    )
    events = events.withColumn("rule_id", first).drop("broken")
    # 같은 번호는 서버가 먼저 받은 것 하나만 둔다. 다시 보낸 것은 일어난 시각이 조금 다를 수 있다.
    same = Window.partitionBy("event_id", F.col("rule_id").isNull()).orderBy(
        F.col("received_at").asc_nulls_last(), "topic", "partition", "offset"
    )
    who = "coalesce(p.user_id, p.author_id, p.follower_id, p.blocker_id, p.reporter_id)"
    what = F.expr(f"struct(event_type, aggregate_type, aggregate_id, {who} AS who)")
    events = events.withColumn("nth", F.row_number().over(same)).withColumn(
        "kept", F.first(what).over(same)
    )
    again = F.when(~what.eqNullSafe(F.col("kept")), "DQ-U02").otherwise("DQ-U01")
    repeated = F.col("rule_id").isNull() & (F.col("nth") > 1)
    return (
        events.withColumn("rule_id", F.when(repeated, again).otherwise(F.col("rule_id")))
        .withColumn("is_simulated", F.expr(fake("session_id", "p.user_id")))
        .drop("nth", "kept")
    )


def first_search_pages(rows):
    """같은 조건·시작 순위에서 같은 목록을 재요청한 경우 처음 반환한 쪽만 펼친다."""
    from pyspark.sql import Window
    from pyspark.sql import functions as F

    page = Window.partitionBy(
        "p.search_id", "p.scope", "p.sort", "p.rank_basis", "p.first_position", "p.post_ids"
    ).orderBy("occurred_at", "event_id")
    return rows.withColumn("page_n", F.row_number().over(page)).where("page_n = 1")


def refine(lake: Lake, rows, days: list[date], raw_days: list[date]) -> None:
    """일어난 날마다 clean의 표를, 받은 날마다 제외한 행을 새로 쓴다."""
    from pyspark.sql import functions as F

    for day in days:
        good = rows.where(F.col("rule_id").isNull() & (F.col("dt") == F.lit(day)))
        lake.write(good.selectExpr(*EVENTS), f"{CLEAN}/events", day)
        for name, (kinds, columns) in TABLES.items():
            source = good.where(F.col("event_type").isin(*kinds))
            if name == "search_results":
                source = first_search_pages(source)
            lake.write(source.selectExpr(*columns), f"{CLEAN}/{name}", day)
    for day in raw_days:
        out = rows.where(F.col("rule_id").isNotNull() & (F.col("raw_dt") == F.lit(day)))
        kept = F.when(F.col("rule_id").startswith("DQ-U"), F.col("event_id"))
        lake.write(
            out.select("topic", "partition", "offset", "rule_id", kept.alias("kept_event_id")),
            f"{CLEAN}/excluded_rows",
            day,
        )


def differ(engine: Engine, table: str, day: date, events, open_end: bool) -> tuple[int, int]:
    """그날 DB에 만든 것과 이벤트를 번호로 견준다. (어긋난 수, DB의 수)를 준다."""
    from pyspark.sql import functions as F

    start, end = bounds(day)
    made = created_in_db(engine, table, start, end)
    rows = events.groupBy("id").agg(F.max("today").alias("today")).collect()
    seen = {row.id: row.today for row in rows}
    lost = made - seen.keys()
    if open_end:  # 자정 직전의 이벤트는 다음 날 폴더에 있다. 아직 없으면 빠진 것으로 보지 않는다.
        lost -= created_in_db(engine, table, end - LAST_MINUTES, end)
    extra = {found for found, today in seen.items() if today} - made
    return len(lost) + len(extra), len(made)


def measure(
    spark, lake: Lake, engine: Engine, rows, day: date
) -> tuple[dict[str, float | None], set[int]]:
    """그날의 품질 값과, 이벤트에는 있지만 DB에 없는 글 번호."""
    from pyspark.sql import functions as F

    around = days_between(day - timedelta(days=1), day + timedelta(days=1))
    raw = rows.where(F.col("raw_dt") == F.lit(day))
    total = raw.count()
    out = {row.rule_id: row["count"] for row in raw.groupBy("rule_id").count().collect()}
    if not total:
        return {"DQ-C03": 0}, set()
    # 위치가 건너뛴 수. 받은 시각의 순서가 뒤바뀐 기록은 앞뒤 날에 있으므로 함께 센다.
    ends = raw.groupBy("topic", "partition").agg(
        F.min("offset").alias("low"), F.max("offset").alias("high")
    )
    inside = (F.col("offset") >= F.col("low")) & (F.col("offset") <= F.col("high"))
    there = rows.join(F.broadcast(ends), ["topic", "partition"]).where(inside).count()
    wide = sum(row.high - row.low + 1 for row in ends.collect())

    place = ["topic", "partition", "offset"]
    span = days_between(day - timedelta(days=LATE_DAYS), day + timedelta(days=1))
    kept = lake.read(f"{CLEAN}/events", span).selectExpr(
        "source_topic AS topic", "source_partition AS partition", "source_offset AS offset"
    )
    placed = kept.unionByName(lake.read(f"{CLEAN}/excluded_rows", [day]).select(*place))
    lost = total - raw.select(*place).join(placed, place).count()

    clean = {name: lake.read(f"{CLEAN}/{name}", [day]) for name in ("events", *TABLES)}
    same = 0
    for name, key in KEYS.items():
        sizes = clean[name].selectExpr("count(*) AS n", f"count(DISTINCT {key}) AS keys").first()
        same += sizes.n - sizes["keys"]
    end = F.lit(bounds(day)[1].strftime("%Y-%m-%d %H:%M:%S")).cast("timestamp")
    seen = (
        clean["events"]
        .agg(
            F.count(F.when(F.col("is_simulated"), 1)).alias("simulated"),
            (end.cast("long") - F.max("occurred_at").cast("long")).alias("quiet"),
        )
        .first()
    )

    posts = (
        reduce(
            lambda left, right: left.unionByName(right),
            (
                clean[name].select("post_id")
                for name in ("post_exposures", "post_views", "video_watches", "reactions")
            ),
        )
        .groupBy("post_id")
        .count()
    )
    used = {row.post_id: row["count"] for row in posts.collect()}
    absent = missing_in_db(engine, "tmi.posts", used)

    start, stop = (at.strftime("%Y-%m-%d %H:%M:%S") for at in bounds(day))
    sources = {
        "DQ-S01": ("posts", "post_changes", "post_id", "post_created_at", "post.created"),
        "DQ-S02": (
            "comments",
            "comment_changes",
            "comment_id",
            "comment_created_at",
            "comment.created",
        ),
        "DQ-S03": ("users", "account_events", "user_id", "occurred_at", "account.created"),
    }
    open_end = not lake.has(RAW, around[-1])
    compared = {}
    for name, (table, source, key, at, kind) in sources.items():
        events = lake.read(f"{CLEAN}/{source}", around).where(F.col("event_type") == kind)
        today = f"{at} >= TIMESTAMP'{start}' AND {at} < TIMESTAMP'{stop}' AS today"
        wrong, made = differ(engine, table, day, events.selectExpr(f"{key} AS id", today), open_end)
        compared[name] = wrong if name == "DQ-S03" else wrong / max(made, 1)
    more = quality.check(spark, lake, engine, day, bounds(day), absent)
    for name in ("DQ-T02", "DQ-T03"):  # 너무 이르거나 늦어 이미 뺀 것도 센다.
        more[name] += out.get(name, 0)
    sizes = {
        (row.raw_dt, row.topic): row["count"]
        for row in rows.groupBy("raw_dt", "topic").count().collect()
    }
    if (times := quality.volume(sizes, day)) is not None:
        more["DQ-C05"] = times
    return {
        "DQ-U01": out.get("DQ-U01", 0) / total,
        "DQ-U02": out.get("DQ-U02", 0),
        "DQ-U03": same,
        "DQ-C01": out.get("DQ-C01", 0),
        "DQ-C02": wide - there,
        "DQ-C03": total,
        "DQ-C04": lost,
        "DQ-V01": out.get("DQ-V01", 0) / total,
        "DQ-V02": out.get("DQ-V02", 0),
        "DQ-V06": seen.simulated,
        "DQ-R01": sum(used[post] for post in absent) / max(sum(used.values()), 1),
        **compared,
        "DQ-T01": seen.quiet if seen.quiet is not None else 86400,
        **more,
    }, absent


def targets(rows, new: list[date], day: date) -> list[date]:
    """다시 만들 날: 새로 저장한 기록이 일어난 날과 어제·그제."""
    from pyspark.sql import functions as F

    fresh = rows.where(F.col("rule_id").isNull() & F.col("raw_dt").isin(new))
    touched = {row.dt for row in fresh.select("dt").distinct().collect()}
    return with_raw(touched | {day, day - timedelta(days=1)}, yesterday())


def run_day(spark, lake: Lake, engine: Engine, day: date) -> Iterator[tuple[date, dict[str, int]]]:
    new = collect(spark, lake, day)
    ahead = days_between(day, day + timedelta(days=LATE_DAYS + 1))
    newest = max(past for past in ahead if lake.has(RAW, past))
    # 다시 만들 날의 기록은 그 전날부터 가장 최근까지의 raw에 있다.
    first = min(new) - timedelta(days=LATE_DAYS + 1)
    rows = judged(lake.read(RAW, days_between(first, newest)), newest).cache()
    days = targets(rows, new, day)
    raw_days = [past for past in days_between(days[0], newest) if lake.has(RAW, past)]
    refine(lake, rows, days, raw_days)

    broken = {}
    for past in days:
        if not lake.has(RAW, past):
            continue
        observed, absent = measure(spark, lake, engine, rows, past)
        if failed := save_checks(engine, past, observed):
            broken[past] = failed
            continue
        yield past, mart.build(spark, lake, past, absent)
    rows.unpersist()
    if broken:
        raise SystemExit(f"중요한 검사가 실패해 분석 표를 바꾸지 않았습니다: {broken}")
    for table in [RAW, *ALL, *(f"{MART}/{name}" for name in mart.TABLES)]:
        if old := lake.prune(table, day):
            print(f"{table}: 보존 기간이 지난 {len(old)}일을 지웠습니다.")


def main() -> None:
    from pyspark.sql import SparkSession

    parser = ArgumentParser(description=__doc__.splitlines()[0])
    last = yesterday()
    parser.add_argument(
        "--date", type=date.fromisoformat, default=last, help="Kafka가 받은 날. 없으면 어제"
    )
    day = parser.parse_args().date
    if day > last:
        raise SystemExit("아직 끝나지 않은 날은 계산하지 않습니다.")
    engine = create_engine(os.environ["ANALYTICS_DATABASE_URL"])
    with recorded(engine, JOB, day) as run:
        spark = (
            SparkSession.builder.appName(f"tmi-lake-daily {day}")
            .config("spark.sql.session.timeZone", "UTC")
            .config("spark.sql.shuffle.partitions", "4")
            .getOrCreate()
        )
        spark.sparkContext.setLogLevel("WARN")
        lake = Lake(spark, os.environ["LAKE_DIR"])
        for past, made in run_day(spark, lake, engine, day):
            run["rows"] += sum(made.values())
            show(past, made)
        run["rows"] += mart.save_funnel(engine, lake, day)
        spark.stop()


if __name__ == "__main__":
    main()
