"""시간별 이용의 확정값. 하루에 한 번, 어제 것을 처음부터 다시 세는 Spark 배치다.

- usage_hourly.py가 1분마다 쓴 잠정값을 지우고, 같은 기준으로 다시 센 값을 넣는다.
- 1분 집계는 늦게 온 기록을 빼고 사람 수를 어림한다. 여기서는 모두 넣고 정확히 센다.
- 두 값이 1%보다 다르면 품질 검사 DQ-S08에 남긴다. 1분 집계가 기록을 빠뜨렸다는 뜻이다.
- 하루 회원 수(dau)는 members_daily.py가 확정한다. 실행 방법과 기준은 USAGE_HOURLY.md에 있다.
"""

import os
from argparse import ArgumentParser
from datetime import date, datetime

from daily import bounds, insert, no_events, recorded, show, utcnow, yesterday
from lake_daily import save_checks
from late import late_days, redo
from members_daily import readable
from post_surge import TOPIC, kafka_options
from sqlalchemy import bindparam, create_engine, text
from sqlalchemy.engine import Connection, Engine
from usage_hourly import FEED, SEARCH, events_in, places_of

JOB = "usage_daily"
GROUP = "tmi-spark-usage-daily"
HOURLY = ("active_users", "sessions", FEED)
ACTIVITY = ("bucket_start", "metric", "dimension", "value", "is_provisional", "computed_at")
SEARCHES = (
    "bucket_start",
    "keyword_id",
    "searches",
    "unique_searchers",
    "zero_results",
    "clicks",
    "is_provisional",
)
DAY = "bucket_start >= :start AND bucket_start < :end"
CLEAR_ACTIVITY = text(
    f"DELETE FROM tmi_admin.activity_hourly WHERE {DAY} AND dimension = 'all' AND metric IN :kinds"
).bindparams(bindparam("kinds", expanding=True))
CLEAR_SEARCH = text(f"DELETE FROM tmi_admin.search_hourly WHERE {DAY}")
# 사람 수는 어림값이라 견주지 않는다. 횟수는 빠진 기록이 없으면 같아야 한다.
BEFORE = {
    FEED: text(
        "SELECT SUM(value), COUNT(*), SUM(is_provisional) FROM tmi_admin.activity_hourly "
        f"WHERE {DAY} AND dimension = 'all' AND metric = '{FEED}'"
    ),
    SEARCH: text(
        "SELECT SUM(searches), COUNT(*), SUM(is_provisional) FROM tmi_admin.search_hourly "
        f"WHERE {DAY}"
    ),
}


def gap(db: Connection, span: dict, rows: list[dict]) -> float | None:
    """1분 집계가 다시 센 값과 얼마나 다른지. 둘 중 큰 비율이다. 이미 확정한 값은 견주지 않는다."""
    gaps = []
    for kind, statement in BEFORE.items():
        old, count, provisional = db.execute(statement, span).one()
        if count and not provisional:
            continue
        new = sum(row["total"] for row in rows if row["kind"] == kind)
        if new or old:
            gaps.append(abs(new - int(old or 0)) / max(new, 1))
    return max(gaps, default=None)


def save(engine: Engine, day: date, rows: list[dict], now: datetime) -> float | None:
    """그날의 행을 모두 바꾸고, 바꾸기 전 값과의 차이를 돌려준다."""
    start, end = (at.replace(tzinfo=None) for at in bounds(day))
    span = {"start": start, "end": end}
    activity = [
        {
            "bucket_start": row["bucket"],
            "metric": row["kind"],
            "dimension": "all",
            # 피드 조회만 사람 수가 아니라 횟수다.
            "value": row["total"] if row["kind"] == FEED else row["people"],
            "is_provisional": False,
            "computed_at": now,
        }
        for row in rows
        if row["kind"] in HOURLY
    ]
    searches = [
        {
            "bucket_start": row["bucket"],
            "keyword_id": row["item"],
            "searches": row["total"],
            "unique_searchers": row["people"],
            "zero_results": row["empty"],
            "clicks": 0,  # 검색 결과를 누른 기록은 아직 수집하지 않는다.
            "is_provisional": False,
        }
        for row in rows
        if row["kind"] == SEARCH
    ]
    with engine.begin() as db:
        found = gap(db, span, rows)
        db.execute(CLEAR_ACTIVITY, span | {"kinds": HOURLY})
        db.execute(CLEAR_SEARCH, span)
        for table, columns, values in (
            ("activity_hourly", ACTIVITY, activity),
            ("search_hourly", SEARCHES, searches),
        ):
            insert(db, table, columns, values)
    return found


# ---- Spark ----


def count(messages, day: date) -> list[dict]:
    from pyspark.sql import functions as F

    start, end = (F.lit(at.strftime("%Y-%m-%d %H:%M:%S")).cast("timestamp") for at in bounds(day))
    events = (
        events_in(messages)
        .where((F.col("at") >= start) & (F.col("at") < end))
        .dropDuplicates(["event_id"])
    )
    counted = (
        places_of(events)
        .where(F.col("kind").isin(*HOURLY, SEARCH))
        .groupBy("kind", "item", F.date_format("bucket", "yyyy-MM-dd HH:mm:ss").alias("bucket"))
        .agg(
            F.count("*").alias("total"),
            F.countDistinct("who").alias("people"),
            F.count(F.when(F.col("result_count") == 0, 1)).alias("empty"),
        )
    )
    # datetime으로 받으면 서버 시간대로 바뀐다. UTC 글자로 받아 그대로 쓴다.
    rows = [row.asDict() for row in counted.collect()]
    return [row | {"bucket": datetime.fromisoformat(row["bucket"])} for row in rows]


def work(spark, engine: Engine, day: date) -> int:
    # 끝은 자르지 않는다. 끝 시각을 주면 순서가 뒤바뀐 기록 앞에서 멈춘다.
    # 날짜는 읽은 뒤 거른다.
    options = kafka_options(os.environ, GROUP) | {
        "startingTimestamp": str(int(bounds(day)[0].timestamp() * 1000)),
        "startingOffsetsByTimestampStrategy": "latest",
    }
    rows = count(spark.read.format("kafka").options(**options).load(), day)
    if not rows:
        raise no_events(day)
    found = save(engine, day, rows, utcnow())
    if found is not None:
        save_checks(engine, day, {"DQ-S08": found})
    totals = {kind: sum(r["total"] for r in rows if r["kind"] == kind) for kind in (FEED, SEARCH)}
    show(day, totals | {"rows": len(rows)})
    return len(rows)


def main() -> None:
    from pyspark.sql import SparkSession

    parser = ArgumentParser(description=__doc__.splitlines()[0])
    last = yesterday()
    parser.add_argument(
        "--date", type=date.fromisoformat, help="한국 시간 날짜. 없으면 어제와, 늦은 기록이 온 날"
    )
    asked = parser.parse_args().date
    day = asked or last
    if day > last:
        raise SystemExit("아직 끝나지 않은 날은 계산하지 않습니다.")
    if not readable(day, utcnow()):
        raise SystemExit(f"{day}의 기록은 Kafka에서 지워졌을 수 있어 계산하지 않습니다.")
    engine = create_engine(os.environ["ANALYTICS_DATABASE_URL"])
    with recorded(engine, JOB, day) as run:
        spark = (
            SparkSession.builder.appName(f"tmi-usage-daily {day}")
            .config("spark.sql.session.timeZone", "UTC")
            .config("spark.sql.shuffle.partitions", "4")
            .getOrCreate()
        )
        spark.sparkContext.setLogLevel("WARN")
        if asked is None:
            late = late_days(spark, GROUP, TOPIC, day)
            redo(engine, JOB, late, lambda past: work(spark, engine, past))
        run["rows"] = work(spark, engine, day)
        spark.stop()


if __name__ == "__main__":
    main()
