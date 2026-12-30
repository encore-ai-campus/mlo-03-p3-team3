"""관리자 통계의 DAU·WAU·MAU와 재방문율. 하루에 한 번, 어제 것을 계산하는 Spark 배치다.

- lake_daily가 정리한 clean에서 그날 활동한 회원 번호만 뽑아 저장소(HDFS)에 하루에 한 조각씩
  남긴다. clean이 없거나 중요한 검사에 실패한 날은 계산하지 않는다.
- activity_hourly: 그날 23시(한국 시간) 자리에 dau, wau, mau를 쓴다.
- retention_cohort: 1일, 7일, 30일 전에 가입한 회원 중 그날 활동한 사람을 센다.
- 다시 실행해도 결과가 같다. 실행 방법과 기준은 MEMBERS_DAILY.md에 있다.
"""

import os
from argparse import ArgumentParser
from collections.abc import Iterable
from datetime import UTC, date, datetime, timedelta

from daily import SERVED, bounds, no_events, recorded, show, utcnow, yesterday
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine

JOB = "members_daily"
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


def members_of(events):
    """활동한 회원 번호. 서버가 내보낸 기록(SERVED)은 활동이 아니다."""
    from pyspark.sql import functions as F

    acted = F.col("user_id").isNotNull() & ~F.col("event_type").isin(*SERVED)
    return events.where(acted).select("user_id").distinct()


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


def collect(lake, store: Store, engine: Engine, day: date) -> None:
    """clean에서 그날의 회원을 다시 뽑는다. clean이 생기기 전의 날은 남겨 둔 조각을 쓴다."""
    from silver import EVENTS, activity, require  # lake_daily.py가 이 파일의 readable을 쓴다.

    if day < yesterday() and not lake.has(EVENTS, day) and store.has(day):
        return
    require(lake, engine, day)
    members = members_of(activity(lake, day)).cache()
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
    from lake import Lake
    from late import redo
    from pyspark.sql import SparkSession
    from silver import rebuilt

    parser = ArgumentParser(description=__doc__.splitlines()[0])
    last = yesterday()
    parser.add_argument(
        "--date",
        type=date.fromisoformat,
        help="한국 시간 날짜. 없으면 어제와, lake_daily가 다시 만든 날",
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
        lake = Lake(spark, os.environ["LAKE_DIR"])
        collect(lake, store, engine, day)
        late = rebuilt(engine, JOB, day) if asked is None else []
        for past in late:
            try:
                collect(lake, store, engine, past)
            except SystemExit as reason:  # 그날의 clean만 쓸 수 없다. 남겨 둔 조각은 그대로다.
                print(reason)
        # 늦은 날이 바뀌면 그날을 포함하는 뒤의 WAU와 MAU도 달라진다.
        after = window(day, (day - late[0]).days + 1)[:0:-1] if late else []
        after = [past for past in after if store.has(past)]
        redo(engine, JOB, after, lambda past: work(store, engine, past))
        run["rows"] = work(store, engine, day)
        spark.stop()


if __name__ == "__main__":
    main()
