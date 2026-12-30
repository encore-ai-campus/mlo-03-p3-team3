"""작성자 주간 성장 지표의 Spark 배치다(요청서 6). 지금은 제재 기록의 하루 사본만 뜬다.

- raw/db_moderation_actions: 조치 한 건이 한 행. 폴더의 날짜는 조치한 날(한국 시간)이다.
- 조치는 추가만 되고 고치지 않는다(되돌리기도 새 행). 그래서 지난 날도 같은 값으로 다시 뜰 수
  있고, 다 뜬 날은 바꾸지 않는다. 광고 거래(ad_mart의 db_ad_transactions)와 같은 방식이다.
- 사유 문장, 운영자, 멱등 키는 읽지 않는다. 실행 방법은 CREATOR_WEEKLY.md에 있다.
"""

import os
from argparse import ArgumentParser
from datetime import date, timedelta

from ad_mart import session, typed
from daily import bounds, recorded, show, yesterday
from lake import RAW_ROOT, Lake
from sqlalchemy import create_engine
from sqlalchemy.engine import Engine

JOB = "creator_weekly"
DAYS = 7  # 한 주. 멈췄던 날도 이 안이면 다음 실행이 채운다.
ACTIONS = f"{RAW_ROOT}/db_moderation_actions"
COPY = (
    "id BIGINT, action_type STRING, target_type STRING, target_id BIGINT, created_at TIMESTAMP",
    "SELECT id, action_type, target_type, target_id, created_at FROM tmi_admin.moderation_actions "
    "WHERE created_at >= :start AND created_at < :end",
)


def copy_actions(spark, lake: Lake, engine: Engine, days: list[date]) -> dict[date, int]:
    """아직 없는 날의 조치를 뜬다. 날마다 (사본의 행 수)를 준다."""
    schema, query = COPY
    made = {}
    for day in days:
        if not lake.has(ACTIONS, day):
            start, end = (at.replace(tzinfo=None) for at in bounds(day))
            with engine.connect() as db:
                rows = typed(db, schema, query, {"start": start, "end": end})
            lake.write(spark.createDataFrame(rows, schema), ACTIONS, day)
        made[day] = lake.read(ACTIONS, [day]).count()
    return made


def run_day(spark, lake: Lake, engine: Engine, day: date) -> dict[str, int]:
    days = [day - timedelta(days=n) for n in range(DAYS - 1, -1, -1)]
    made = copy_actions(spark, lake, engine, days)
    if old := lake.prune(ACTIONS, day):
        print(f"{ACTIONS}: 보존 기간이 지난 {len(old)}일을 지웠습니다.")
    return {ACTIONS: made[day]}


def main() -> None:
    parser = ArgumentParser(description=__doc__.splitlines()[0])
    last = yesterday()
    parser.add_argument(
        "--date", type=date.fromisoformat, default=last, help="마지막으로 뜰 날. 없으면 어제"
    )
    day = parser.parse_args().date
    if day > last:
        raise SystemExit("아직 끝나지 않은 날은 뜨지 않습니다.")
    engine = create_engine(os.environ["ANALYTICS_DATABASE_URL"])
    with recorded(engine, JOB, day, backfill=day != last) as run:
        spark = session(f"tmi-creator-weekly {day}")
        made = run_day(spark, Lake(spark, os.environ["LAKE_DIR"]), engine, day)
        run["rows"] = sum(made.values())
        show(day, made)
        spark.stop()


if __name__ == "__main__":
    main()
