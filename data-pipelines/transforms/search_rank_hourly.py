"""검색 순위 집계. 같은 회원이 한 분에 같은 말을 찾은 횟수는 한 번으로 제한한다."""

import os
from argparse import ArgumentParser
from datetime import UTC, date, datetime, timedelta

from daily import FAKE_IDS, KST, bounds, fake, insert, recorded, utcnow, yesterday
from sqlalchemy import DateTime, create_engine, text

HOUR = timedelta(hours=1)
JOB = "search_rank_hourly"


def kafka_searches(messages):
    """잠정 집계용 검색 완료만 Gold와 같은 열로 만든다."""
    from pyspark.sql import functions as F

    schema = (
        "event_id STRING, event_type STRING, schema_version INT, occurred_at TIMESTAMP, session_id STRING, "
        "payload STRUCT<search_id: STRING, user_id: BIGINT, keyword_id: BIGINT, scope: STRING>"
    )
    event = F.from_json(F.col("value").cast("string"), schema).alias("e")
    return (
        messages.select(event)
        .where(
            (F.col("e.event_type") == "search.completed")
            & F.col("e.event_id").isNotNull()
        )
        .where(F.col("e.schema_version") == 1)
        .where(~F.expr(fake("e.session_id", "e.payload.user_id")))
        .select(
            "e.payload.search_id",
            F.col("e.occurred_at").alias("searched_at"),
            "e.payload.user_id",
            "e.payload.keyword_id",
            F.col("e.payload.scope").alias("search_scope"),
        )
    )


def ranking_minutes(searches, start: datetime, end: datetime):
    """#354와 동일한 정각 기준 1분 버킷이다. 품질 계산에 쓰는 입력은 수정하지 않는다."""
    from pyspark.sql import functions as F

    # 시간 경계에서 파이썬 프로세스의 로컬 시간대에 영향받지 않도록 Spark UTC로 해석한다.
    return (
        searches.where(
            F.col("user_id").between(1, FAKE_IDS - 1) & (F.col("keyword_id") > 0)
        )
        .where(F.col("search_scope").isin("all", "posts", "tags"))
        .where(F.length(F.trim("search_id")) > 0)
        .where(
            (F.col("searched_at") >= F.lit(str(start)).cast("timestamp"))
            & (F.col("searched_at") < F.lit(str(end)).cast("timestamp"))
        )
        .dropDuplicates(["search_id"])
        .select(
            "user_id",
            "keyword_id",
            F.date_trunc("minute", "searched_at").alias("minute"),
        )
        .distinct()
    )


def aggregate(searches, start: datetime, end: datetime) -> list[dict]:
    from pyspark.sql import functions as F

    hour = F.date_format(F.date_trunc("hour", "minute"), "yyyy-MM-dd HH:mm:ss")
    grouped = (
        ranking_minutes(searches, start, end)
        .groupBy(hour.alias("bucket_start"), "keyword_id")
        .agg(
            F.count("*").alias("searches"),
            F.countDistinct("user_id").alias("unique_searchers"),
        )
    )
    return [
        row.asDict() | {"bucket_start": datetime.fromisoformat(row.bucket_start)}
        for row in grouped.collect()
    ]


def coverage(messages, start, end):
    """입력 자체가 없는 시간을 잠정 0건으로 처리하지 않는다."""
    from pyspark.sql import functions as F

    schema = "event_id STRING, event_type STRING, occurred_at TIMESTAMP"
    slots = (
        messages.select(F.from_json(F.col("value").cast("string"), schema).alias("e"))
        .where("e.event_id IS NOT NULL AND e.event_type IS NOT NULL")
        .select(
            F.date_format(
                F.date_trunc("hour", "e.occurred_at"), "yyyy-MM-dd HH:mm:ss"
            ).alias("at")
        )
        .where("at IS NOT NULL")
        .distinct()
    )
    known = [datetime.fromisoformat(r.at) for r in slots.collect()]
    return sorted(at for at in known if start <= at < end)


COLUMNS = (
    "bucket_start",
    "keyword_id",
    "searches",
    "unique_searchers",
    "computed_at",
    "is_provisional",
)


def lock_hour(db, at, now):
    """동시에 최초 발행해도 한 작업만 이 시간을 교체하도록 0번 키를 먼저 확보한다."""
    sqlite = db.dialect.name == "sqlite"
    claim = (
        "INSERT INTO tmi_admin.search_rank_hourly "
        "(bucket_start,keyword_id,searches,unique_searchers,computed_at,is_provisional) "
        "VALUES (:at,0,0,0,:now,1) "
    )
    claim += (
        "ON CONFLICT(bucket_start,keyword_id) DO NOTHING"
        if sqlite
        else "ON DUPLICATE KEY UPDATE keyword_id=keyword_id"
    )
    db.execute(text(claim), {"at": at, "now": now})
    query = (
        "SELECT computed_at,is_provisional FROM tmi_admin.search_rank_hourly "
        "WHERE bucket_start=:at AND keyword_id=0"
    )
    if not sqlite:
        query += " FOR UPDATE"
    return db.execute(text(query).columns(computed_at=DateTime()), {"at": at}).one()


def save(engine, hours, rows, now, *, provisional, source=None):
    """입력 정각을 한 트랜잭션으로 교체한다. 잠정치로 확정값을 덮지 않는다."""
    hours = sorted(set(hours))
    if not hours or any(
        t.tzinfo is not None or t.minute or t.second or t.microsecond for t in hours
    ):
        raise ValueError("UTC 정각 기준 시각이 필요합니다.")
    keys = set()
    for row in rows:
        at, key = row["bucket_start"], row["keyword_id"]
        if (
            at not in hours
            or key <= 0
            or (at, key) in keys
            or not 0 < row["unique_searchers"] <= row["searches"]
        ):
            raise ValueError("잘못된 순위 집계입니다.")
        keys.add((at, key))

    now = now.replace(microsecond=now.microsecond // 1000 * 1000)
    lock = source is not None and engine.dialect.name in {"mysql", "mariadb"}
    if lock:
        # 발행 도중 새로 끝난 Gold 실행도 마지막 확인에서 볼 수 있어야 한다.
        engine = engine.execution_options(isolation_level="READ COMMITTED")
    with engine.begin() as db:
        if lock:
            # 실행 기록 전체의 범위 잠금 대신 입력 기준 실행 한 행과 시간별 처리 표지만 잠근다.
            db.execute(
                text("SELECT id FROM tmi_admin.pipeline_runs WHERE id=:id FOR UPDATE"),
                {"id": source.id},
            ).first()

        def sql_time(value):
            # SQLite의 기본 변환기는 정각의 소수부를 버린다. 관리자 ORM과 경계를 일치시킨다.
            if db.dialect.name == "sqlite":
                return value.isoformat(" ", timespec="microseconds")
            return value

        accepted = set()
        for at in hours:
            old = lock_hour(db, sql_time(at), sql_time(now))
            if provisional and (not old.is_provisional or old.computed_at > now):
                continue
            db.execute(
                text("DELETE FROM tmi_admin.search_rank_hourly WHERE bucket_start=:at"),
                {"at": sql_time(at)},
            )
            accepted.add(at)
        entries = [row for row in rows if row["bucket_start"] in accepted]
        markers = [
            {"bucket_start": at, "keyword_id": 0, "searches": 0, "unique_searchers": 0}
            for at in sorted(accepted)
        ]
        if markers:
            insert(
                db,
                JOB,
                COLUMNS,
                [
                    row
                    | {
                        "bucket_start": sql_time(row["bucket_start"]),
                        "computed_at": sql_time(now),
                        "is_provisional": provisional,
                    }
                    for row in markers + entries
                ],
            )
        if source is not None and latest(db, (hours[0] + KST).date()) != source:
            raise SystemExit("집계 중 search_daily가 바뀌어 기존 순위를 유지합니다.")
    return len(entries)


def latest(db, day):
    return db.execute(
        text(
            "SELECT id,status,rows_written FROM tmi_admin.pipeline_runs "
            "WHERE job='search_daily' AND partition_dt=:day ORDER BY id DESC LIMIT 1"
        ),
        {"day": day.isoformat()},
    ).first()


def finalize(lake, engine, day):
    from search_daily import FACT

    with engine.connect() as db:
        previous = latest(db, day)
    if not previous or previous.status != "success" or not lake.has(FACT, day):
        raise SystemExit("검색 Gold가 완료되지 않아 기존 순위를 유지합니다.")
    start, end = (at.replace(tzinfo=None) for at in bounds(day))
    rows = lake.read(FACT, [day]).cache()
    try:
        if rows.count() != previous.rows_written:
            raise SystemExit("검색 Gold 건수가 일치하지 않아 기존 순위를 유지합니다.")
        totals = aggregate(rows, start, end)
        return save(
            engine,
            [start + i * HOUR for i in range(24)],
            totals,
            utcnow(),
            provisional=False,
            source=previous,
        )
    finally:
        rows.unpersist()


def recent(engine, spark, start, end):
    from post_surge import kafka_options

    options = kafka_options(os.environ, "tmi-spark-search-rank")
    options.pop("startingOffsets")
    options.update(
        {
            "startingTimestamp": str(
                int(
                    (start - timedelta(minutes=1)).replace(tzinfo=UTC).timestamp()
                    * 1000
                )
            ),
            "startingOffsetsByTimestampStrategy": "latest",
            "failOnDataLoss": "true",
        }
    )
    started = utcnow()
    messages = spark.read.format("kafka").options(**options).load().cache()
    try:
        hours = coverage(messages, start, end)
        if not hours:
            # 새벽에는 활동이 없는 시간이 흔하다. 실패로 끝내면 진짜 실패를 알아볼 수 없다.
            print("활동 입력이 없어 기존 순위를 유지합니다.")
            return 0
        totals = aggregate(kafka_searches(messages), start, end)
        return save(engine, hours, totals, started, provisional=True)
    finally:
        messages.unpersist()


def main():
    from ad_mart import session
    from lake import Lake

    parser = ArgumentParser(description=__doc__)
    period = parser.add_mutually_exclusive_group()
    period.add_argument(
        "--date", type=date.fromisoformat, help="확정할 한국 날짜. 생략하면 어제"
    )
    period.add_argument(
        "--recent", type=int, choices=range(1, 25), help="잠정 집계할 최근 완료 시간 수"
    )
    args = parser.parse_args()
    if args.date and args.date > yesterday():
        parser.error("아직 끝나지 않은 날은 확정할 수 없습니다.")
    end = utcnow().replace(minute=0, second=0, microsecond=0)
    day = (end + KST - HOUR).date() if args.recent else args.date or yesterday()
    engine = create_engine(os.environ["ANALYTICS_DATABASE_URL"])
    # 앱 이름은 예약 이름(작업 ID)과 같다. 확정에는 날짜를 붙여 날짜 없는 옛 공용 이름과 구분한다.
    spark = session("tmi-rank-recent" if args.recent else f"tmi-search-rank-hourly {day}")
    try:
        with recorded(engine, JOB if not args.recent else JOB + "_recent", day) as run:
            if args.recent:
                run["rows"] = recent(engine, spark, end - args.recent * HOUR, end)
            else:
                run["rows"] = finalize(Lake(spark, os.environ["LAKE_DIR"]), engine, day)
    finally:
        spark.stop()
        engine.dispose()


if __name__ == "__main__":
    main()
