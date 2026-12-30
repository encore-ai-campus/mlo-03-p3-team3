"""배치가 돈 뒤에 도착한 기록 찾기. 발행기가 멈췄다 켜지면 글, 댓글, 좋아요가 몇 시간씩 늦게 온다.

2026-12-28 밤에는 약 11시간 멈춰 3,600건 넘게 다음 날 아침에 왔다. 새벽 배치는 어제만 세므로 이런
기록이 빠진 채로 남는다. 늦은 기록이 일어난 날을 찾아 그날도 다시 계산한다.
"""

from collections.abc import Callable, Iterable
from datetime import UTC, date, datetime, timedelta

from daily import KST, asked_day, batch, bounds, fake, recorded, utcnow, yesterday
from members_daily import readable
from post_surge import kafka_since
from sqlalchemy.engine import Engine

RUNS = timedelta(hours=4)  # 새벽 배치는 한국 시간 4시 30분부터 돈다. 그 전에 온 것은 이미 셌다.


def redo(engine: Engine, job: str, days: Iterable[date], work: Callable[[date], int]) -> None:
    """지난 날을 다시 계산한다. 그날 셀 것이 없으면 넘어가고 어제 계산은 계속한다."""
    for past in days:
        print(f"{past}: 늦게 도착한 기록이 있어 다시 계산합니다.")
        try:
            with recorded(engine, job, past, backfill=True) as run:
                run["rows"] = work(past)
        except SystemExit as reason:
            print(reason)


def recount(doc: str, job: str, app: str, group: str, topics: str, work: Callable) -> None:
    """어제와, 늦은 기록이 온 날을 Kafka에서 다시 세는 배치. --date가 있으면 그날만 센다."""
    asked = asked_day(doc, "한국 시간 날짜. 없으면 어제와, 늦은 기록이 온 날")
    day = asked or yesterday()
    if not readable(day, utcnow()):
        raise SystemExit(f"{day}의 기록은 Kafka에서 지워졌을 수 있어 계산하지 않습니다.")
    with batch(job, day, f"{app} {day}") as (run, spark, engine):
        if asked is None:
            late = late_days(spark, group, topics, day)
            redo(engine, job, late, lambda past: work(spark, engine, past))
        run["rows"] = work(spark, engine, day)


# ---- Spark ----


def arrived(spark, group: str, topics: str, since: datetime):
    """그 시각 뒤에 Kafka에 도착한 기록이 일어난 시각(at)."""
    from pyspark.sql import functions as F

    messages = kafka_since(spark, group, topics, since)
    return happened(
        messages.where(F.col("timestamp") >= F.lit(since.isoformat()).cast("timestamp"))
    )


def happened(messages):
    from pyspark.sql import functions as F

    schema = (
        "event_id STRING, occurred_at TIMESTAMP, session_id STRING, payload STRUCT<user_id: BIGINT>"
    )
    event = F.from_json(F.col("value").cast("string"), schema).alias("e")
    return (
        messages.select(event)
        .where(F.col("e.event_id").isNotNull())
        .where(~F.expr(fake("e.session_id", "e.payload.user_id")))
        .select(F.col("e.occurred_at").alias("at"))
    )


def late_days(spark, group: str, topics: str, day: date) -> list[date]:
    """day보다 앞선 날 가운데, 그날을 계산한 뒤에야 도착한 기록이 있는 날."""
    from pyspark.sql import functions as F

    start = bounds(day)[0]
    events = arrived(spark, group, topics, start + RUNS)
    events = events.where(F.col("at") < F.lit(start.isoformat()).cast("timestamp"))
    local = F.to_date(F.col("at") + F.expr(f"INTERVAL {KST.seconds // 3600} HOURS"))
    found = {row.day for row in events.select(local.alias("day")).distinct().collect()}
    return sorted(past for past in found if readable(past, utcnow()))


def oldest(spark, group: str, topics: str, since: datetime) -> datetime | None:
    """그 시각(UTC) 뒤에 도착한 기록 가운데 가장 먼저 일어난 것의 시각."""
    from pyspark.sql import functions as F

    events = arrived(spark, group, topics, since.replace(tzinfo=UTC))
    # datetime으로 받으면 서버 시간대로 바뀐다. UTC 글자로 받는다.
    found = events.agg(F.date_format(F.min("at"), "yyyy-MM-dd HH:mm:ss").alias("at")).first().at
    return found and datetime.fromisoformat(found)
