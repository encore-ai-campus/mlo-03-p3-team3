"""배치가 돈 뒤에 도착한 기록 (transforms/late.py). Spark 없이 날짜와 실행 기록만 본다."""

from datetime import date, datetime, timedelta

import content_hourly as content
import late
import pytest
from sqlalchemy import text

from tests.batch import make

NOW = datetime(2026, 12, 29, 3, 10)
START = datetime(2026, 12, 28, 3)  # 지난 24시간의 처음


@pytest.fixture
def db(split_db):
    engine = split_db("tmi_admin")
    with engine.begin() as connection:
        make(connection, "tmi_admin.pipeline_runs")
    return engine


def test_a_day_without_anything_to_count_does_not_stop_the_rest(db):
    def work(day):
        if day.day == 26:
            raise SystemExit("셀 것이 없습니다.")
        return 7

    late.redo(db, "trend_daily", [date(2026, 12, 26), date(2026, 12, 27)], work)
    with db.connect() as connection:
        runs = connection.execute(
            text(
                "SELECT partition_dt, status, rows_written, is_backfill "
                "FROM tmi_admin.pipeline_runs ORDER BY id"
            )
        ).all()
    assert [tuple(run) for run in runs] == [
        ("2026-12-26", "failed", 0, 1),
        ("2026-12-27", "success", 7, 1),
    ]


def test_a_real_failure_stops_the_batch(db):
    def work(_day):
        raise RuntimeError("DB에 닿지 못함")

    with pytest.raises(RuntimeError):
        late.redo(db, "trend_daily", [date(2026, 12, 27)], work)


def test_content_starts_from_the_oldest_late_event():
    assert content.reach(START, None, NOW) == START
    assert content.reach(START, START + timedelta(hours=2), NOW) == START
    # 이틀 전 기록이 늦게 왔다. 그 시간의 처음부터 센다.
    assert content.reach(START, datetime(2026, 12, 26, 13, 44), NOW) == datetime(2026, 12, 26, 13)
    # Kafka에서 지워지기 시작한 시간은 덮어쓰지 않는다.
    assert content.reach(START, datetime(2026, 12, 18, 7), NOW) == datetime(2026, 12, 23, 4)
