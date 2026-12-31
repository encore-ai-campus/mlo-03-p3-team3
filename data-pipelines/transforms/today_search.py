"""오늘 끝난 시간까지의 검색 품질을 낮 동안 잠정값으로 보여 주는 Spark 배치다.

- 같은 기록으로 오늘의 광고 성과(today_ads.py)도 넣는다. Kafka는 한 번만 읽는다.
- 오늘 받은 이벤트를 정리해 TODAY_DIR에 두고 실행할 때마다 새로 쓴다. 확정 폴더는 읽기만 한다.
- search_quality_hourly의 오늘 행은 모두 is_provisional=1이다. 다음 날 새벽 배치가 확정값으로 바꾼다.
- 새벽 배치가 보는 실행 이력(lake_daily, search_daily)과 품질 검사 결과는 쓰지 않는다.
- 다른 배치가 돌고 있으면 건너뛴다(run_batch.sh). 자세한 기준은 SEARCH_QUALITY_HOURLY.md에 있다.
"""

import os
from collections.abc import Iterable
from datetime import date, datetime, timedelta
from pathlib import PurePosixPath
from posixpath import normpath
from urllib.parse import urlsplit

import search_daily
import search_quality_hourly as quality
import today_ads
from ad_mart import session
from daily import bounds, no_events, recorded, show, utcnow, yesterday
from lake import RAW, Lake
from lake_daily import judged, received, refine
from quality import missing_in_db
from sqlalchemy import create_engine
from sqlalchemy.engine import Engine

JOB = "today_search"


def today() -> date:
    return yesterday() + timedelta(days=1)


class Today(Lake):
    """오늘 것만 따로 두고, 지난 날은 확정 폴더에서 읽는다. 지난 날은 쓰지 못한다."""

    def __init__(self, lake: Lake, root: str, day: date):
        self.past, self.day = lake, day
        super().__init__(lake.spark, root)

    def path(self, table: str, day: date | None = None) -> str:
        return super().path(table, day) if day == self.day else self.past.path(table, day)

    def write(self, frame, table: str, day: date | None, *by: str) -> None:
        if day != self.day:
            raise ValueError(f"오늘이 아닌 날은 쓰지 않습니다: {table} {day}")
        super().write(frame, table, day, *by)

    def read(self, table: str, days: Iterable[date], merge: bool = False):
        days = list(days)
        past = [day for day in days if day != self.day and self.past.has(table, day)]
        found = [self.past.read(table, past, merge)] if past else []
        if self.day in days:
            reader = self.spark.read.option("basePath", f"{self.root}/{table}")
            found.append(reader.parquet(self.path(table, self.day)))
        first, *rest = found
        for frame in rest:
            first = first.unionByName(frame, allowMissingColumns=True)
        return first

    def clear(self) -> None:
        """지난 회차의 파일을 지운다. 설정이 잘못되면 원본까지 지울 수 있어 경로부터 확인한다."""
        root, kept = (
            PurePosixPath(normpath(urlsplit(at).path or "/")) for at in (self.root, self.past.root)
        )
        if root.name != "today" or root == kept or root in kept.parents:
            raise SystemExit(f"TODAY_DIR을 확인하세요. 지우지 않았습니다: {self.root}")
        self.fs.delete(self.hadoop.Path(self.root), True)


def build(lake: Today, engine: Engine, day: date, now: datetime) -> int:
    from pyspark.sql import functions as F

    lake.clear()
    messages = received(lake.spark, day).cache()
    if messages.isEmpty():
        raise no_events(day)
    lake.write(messages, RAW, day, "event_type")
    messages.unpersist()
    rows = judged(lake.read(RAW, [day]), day).cache()
    refine(lake, rows, [day], [day])
    rows.unpersist()

    # 아직 끝나지 않은 시간은 검색이 적은 것처럼 보이므로 뺀다.
    hour = f"{now.replace(minute=0, second=0, microsecond=0)}"
    facts, used = search_daily.facts(lake, [day], day, now)
    facts = facts.where(F.col("searched_at") < F.lit(hour).cast("timestamp")).cache()
    if not (count := facts.count()):
        return 0
    made = quality.aggregate(facts, day, count)
    for frame in (facts, *used):
        frame.unpersist()
    if missing_in_db(engine, "tmi.search_keywords", (row["keyword_id"] for row in made)):
        raise SystemExit(f"{day} 검색어 사전에 없는 번호가 있어 저장하지 않았습니다.")
    if day != today():  # 자정을 넘겼으면 새벽 배치의 몫이다.
        raise SystemExit(f"{day}이 끝나 잠정값을 저장하지 않았습니다.")
    return quality.save(engine, day, [row | {"is_provisional": True} for row in made], utcnow())


def save_ads(lake: Today, engine: Engine, day: date) -> int:
    rows = today_ads.measure(lake, engine, day)
    if day != today():  # 자정을 넘겼으면 새벽 배치의 몫이다.
        raise SystemExit(f"{day}이 끝나 잠정값을 저장하지 않았습니다.")
    return today_ads.mart.publish(engine, day, rows)


def main() -> None:
    engine = create_engine(os.environ["ANALYTICS_DATABASE_URL"])
    now, day = utcnow(), today()
    if now.replace(minute=0, second=0, microsecond=0) <= bounds(day)[0].replace(tzinfo=None):
        raise SystemExit("오늘 끝난 시간이 아직 없습니다.")
    spark = session(f"tmi-today-search {day}")
    lake = Today(Lake(spark, os.environ["LAKE_DIR"]), os.environ["TODAY_DIR"], day)
    lake.clear()  # 정리에 실패했을 때 광고가 지난 회차의 기록을 읽지 않게 한다.
    failed = None
    try:
        with recorded(engine, JOB, day) as run:
            run["rows"] = build(lake, engine, day, now)
            show(day, {"search_quality_hourly(잠정)": run["rows"]})
    except SystemExit as reason:  # 검색만 저장하지 못했다. 광고는 따로 계산한다.
        failed = reason
    if lake.has(today_ads.mart.EVENTS, day):
        with recorded(engine, today_ads.JOB, day) as run:
            run["rows"] = save_ads(lake, engine, day)
            show(day, {"ad_mart(잠정)": run["rows"]})
    spark.stop()
    if failed:
        raise failed


if __name__ == "__main__":
    main()
