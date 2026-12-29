"""관리자 통계의 DAU·WAU·MAU와 재방문율. 하루에 한 번, 어제 것을 계산하는 Spark 배치다.

- Kafka의 행동 토픽에서 그날 활동한 회원 번호만 뽑아 저장소(HDFS)에 하루에 한 조각씩 남긴다.
  행동 원본은 Kafka에 7일, MongoDB에 30일만 있어 새벽에 계산하면 MAU의 첫날이 이미 줄어 있다.
- activity_hourly: 그날 23시(한국 시간) 자리에 dau, wau, mau를 쓴다.
- retention_cohort: 1일, 7일, 30일 전에 가입한 회원 중 그날 활동한 사람을 센다.
- 다시 실행해도 결과가 같다. 실행 방법과 기준은 MEMBERS_DAILY.md에 있다.
"""

import os
from argparse import ArgumentParser
from collections.abc import Iterable
from datetime import UTC, date, datetime, timedelta

from daily import bounds, fake, no_events, recorded, show, utcnow, yesterday
from post_surge import TOPIC, kafka_options
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine

JOB = "members_daily"
GROUP = "tmi-spark-members"
WINDOWS = {"dau": 1, "wau": 7, "mau": 30}
RETURNS = (1, 7, 30)
IN_KAFKA = timedelta(days=6)  # 토픽은 7일을 둔다. 지워지기 시작한 날을 읽지 않게 하루를 뺀다.

SAVE_ACTIVITY = text(
    "REPLACE INTO tmi_admin.activity_hourly "
    "(bucket_start, metric, dimension, value, is_provisional, computed_at) "
    "VALUES (:bucket, :metric, 'all', :value, :provisional, :now)"
)
SAVE_RETENTION = text(
    "REPLACE INTO tmi_admin.retention_cohort "
    "(cohort_date, day_n, cohort_size, retained, is_final) "
    "VALUES (:joined, :day_n, :size, :kept, 1)"
)
JOINED = text(
    "SELECT id FROM tmi.users WHERE role = 'member' AND created_at >= :start AND created_at < :end"
)


def readable(day: date, now: datetime) -> bool:
    """그날의 처음부터 끝까지 Kafka에 남아 있다."""
    return bounds(day)[0] > now.replace(tzinfo=UTC) - IN_KAFKA


def window(day: date, days: int) -> list[date]:
    """그날을 포함한 최근 며칠."""
    return [day - timedelta(days=back) for back in range(days)]


def returned(engine: Engine, day: date, active: set[int]) -> list[dict]:
    """가입한 날별로, 그날 다시 온 회원 수. 가입한 사람이 없던 날은 넣지 않는다."""
    rows = []
    with engine.connect() as db:
        for days in RETURNS:
            joined = day - timedelta(days=days)
            start, end = (at.replace(tzinfo=None) for at in bounds(joined))
            members = set(db.scalars(JOINED, {"start": start, "end": end}))
            if members:
                kept = len(members & active)
                rows.append({"joined": joined, "day_n": days, "size": len(members), "kept": kept})
    return rows


def save(
    engine: Engine, day: date, counts: dict[str, tuple[int, bool]], cohorts: list[dict]
) -> int:
    """활동 수와 재방문을 함께 저장한다. 다시 계산하면 같은 행을 바꾼다."""
    bucket = bounds(day)[1].replace(tzinfo=None) - timedelta(hours=1)
    now = utcnow()
    activity = [
        {"bucket": bucket, "metric": name, "value": value, "provisional": not whole, "now": now}
        for name, (value, whole) in counts.items()
    ]
    with engine.begin() as db:
        db.execute(SAVE_ACTIVITY, activity)
        if cohorts:
            db.execute(SAVE_RETENTION, cohorts)
    return len(activity) + len(cohorts)


# ---- Spark ----


def members_of(messages, day: date):
    """그날 활동한 회원 번호. 광고를 내보낸 기록(ad.served)은 서버가 남기므로 활동이 아니다."""
    from pyspark.sql import functions as F

    schema = (
        "event_type STRING, occurred_at TIMESTAMP, session_id STRING, "
        "payload STRUCT<user_id: BIGINT>"
    )
    event = F.from_json(F.col("value").cast("string"), schema).alias("e")
    start, end = (F.lit(at.strftime("%Y-%m-%d %H:%M:%S")).cast("timestamp") for at in bounds(day))
    return (
        messages.select(event)
        .where((F.col("e.occurred_at") >= start) & (F.col("e.occurred_at") < end))
        .where(F.col("e.event_type") != "ad.served")
        .where(~F.expr(fake("e.session_id", "e.payload.user_id")))
        .select(F.col("e.payload.user_id").alias("user_id"))
        .where(F.col("user_id").isNotNull())
        .distinct()
    )


class Store:
    """하루에 폴더 하나. 다 쓴 폴더에만 _SUCCESS가 있다."""

    def __init__(self, spark, root: str):
        self.spark, self.root = spark, root.rstrip("/")

    def path(self, day: date) -> str:
        return f"{self.root}/dt={day}"

    def has(self, day: date) -> bool:
        done = self.spark._jvm.org.apache.hadoop.fs.Path(f"{self.path(day)}/_SUCCESS")
        return done.getFileSystem(self.spark._jsc.hadoopConfiguration()).exists(done)

    def write(self, day: date, members) -> None:
        members.coalesce(1).write.mode("overwrite").parquet(self.path(day))

    def read(self, days: Iterable[date]):
        return self.spark.read.schema("user_id BIGINT").parquet(*map(self.path, days))


def collect(spark, store: Store, day: date) -> None:
    """Kafka에 남아 있는 날은 다시 뽑고, 지난 날은 남겨 둔 조각을 쓴다."""
    if not readable(day, utcnow()):
        if store.has(day):
            return
        raise SystemExit(f"{day}의 기록은 Kafka에서 지워졌고 남겨 둔 것도 없어 계산하지 않습니다.")
    # 끝은 자르지 않는다. 끝 시각을 주면 순서가 뒤바뀐 기록 앞에서 멈춘다. 날짜는 읽은 뒤 거른다.
    options = kafka_options(os.environ, GROUP) | {
        "startingTimestamp": str(int(bounds(day)[0].timestamp() * 1000)),
        # 그 시각 뒤로 새 기록이 없는 파티션은 읽을 것이 없다.
        "startingOffsetsByTimestampStrategy": "latest",
    }
    members = members_of(spark.read.format("kafka").options(**options).load(), day).cache()
    if members.isEmpty():
        raise no_events(day)
    store.write(day, members)
    members.unpersist()


def count(store: Store, day: date) -> dict[str, tuple[int, bool]]:
    """기간마다 고유 회원 수와, 그 기간의 조각이 모두 있었는지."""
    saved = [past for past in window(day, max(WINDOWS.values())) if store.has(past)]
    counts = {}
    for name, days in WINDOWS.items():
        found = [past for past in window(day, days) if past in saved]
        counts[name] = (store.read(found).distinct().count(), len(found) == days)
    return counts


def work(store: Store, engine: Engine, day: date) -> int:
    counts = count(store, day)
    active = {row.user_id for row in store.read([day]).collect()}
    cohorts = returned(engine, day, active)
    back = {f"D{row['day_n']}": row["kept"] for row in cohorts}
    show(day, {name: value for name, (value, _) in counts.items()} | back)
    return save(engine, day, counts, cohorts)


def main() -> None:
    from late import late_days, redo  # late.py가 이 파일의 readable을 쓴다.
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
    engine = create_engine(os.environ["ANALYTICS_DATABASE_URL"])
    with recorded(engine, JOB, day) as run:
        spark = (
            SparkSession.builder.appName(f"tmi-members-daily {day}")
            .config("spark.sql.session.timeZone", "UTC")
            .config("spark.sql.shuffle.partitions", "4")
            .getOrCreate()
        )
        spark.sparkContext.setLogLevel("WARN")
        store = Store(spark, os.environ["MEMBER_DAYS_DIR"])
        late = late_days(spark, GROUP, TOPIC, day) if asked is None else []
        for past in late:
            try:
                collect(spark, store, past)
            except SystemExit as reason:  # 회원의 활동이 아닌 기록만 늦게 왔다.
                print(reason)
        # 늦은 날이 바뀌면 그날을 포함하는 뒤의 WAU와 MAU도 달라진다.
        after = window(day, (day - late[0]).days + 1)[:0:-1] if late else []
        after = [past for past in after if store.has(past)]
        redo(engine, JOB, after, lambda past: work(store, engine, past))
        collect(spark, store, day)
        run["rows"] = work(store, engine, day)
        spark.stop()


if __name__ == "__main__":
    main()
