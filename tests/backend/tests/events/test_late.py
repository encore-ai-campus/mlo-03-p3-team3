"""배치가 돈 뒤에 도착한 기록 (transforms/late.py). Spark 없이 날짜와 실행 기록만 본다."""

import re
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import create_engine, event, text

ROOT = Path(__file__).resolve().parents[4]
TRANSFORMS = ROOT / "data-pipelines/transforms"
sys.path.insert(0, str(TRANSFORMS))
import content_hourly as content  # noqa: E402
import late  # noqa: E402

NOW = datetime(2026, 12, 29, 3, 10)
START = datetime(2026, 12, 28, 3)  # 지난 24시간의 처음


@pytest.fixture
def db(tmp_path):
    engine = create_engine("sqlite://")

    @event.listens_for(engine, "connect")
    def attach(connection, _record):
        connection.execute(f"ATTACH DATABASE '{(tmp_path / 'a.db').as_posix()}' AS tmi_admin")

    with engine.begin() as connection:
        connection.execute(
            text(
                "CREATE TABLE tmi_admin.pipeline_runs (id INTEGER PRIMARY KEY, job, partition_dt, "
                "is_backfill, status, rows_written, started_at, ended_at)"
            )
        )
    yield engine
    engine.dispose()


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


def test_daily_batches_start_after_the_hour_late_events_are_counted_from():
    """RUNS 뒤에 온 것만 늦은 것으로 본다. 배치가 그보다 먼저 돌면 사이에 온 기록을 놓친다."""
    for path in TRANSFORMS.glob("*_daily.py"):
        if "late_days(" not in path.read_text("utf-8"):
            continue
        timer = ROOT / f"infra/systemd/tmi-spark-batch@{path.stem}.timer"
        found = re.search(r"OnCalendar=\S+ (\d+):(\d+):00 Asia/Seoul", timer.read_text("utf-8"))
        assert timedelta(hours=int(found[1]), minutes=int(found[2])) >= late.RUNS, path.stem
