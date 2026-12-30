"""검색 예약의 한국 날짜, 재실행 차단, 선행 작업 상태를 임시 DB에서 확인한다."""

import sys
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import create_engine, event, text

TRANSFORMS = Path(__file__).resolve().parents[4] / "data-pipelines/transforms"
sys.path.insert(0, str(TRANSFORMS))
import search_schedule as schedule  # noqa: E402

DAY = date(2026, 12, 30)
PREVIOUS = DAY - timedelta(days=1)
HOUR = datetime(2026, 12, 31, 23)
HOURLY = [("rank_recent", "search_rank_hourly_recent"), ("hourly_tags", "content_tag_hourly")]


@pytest.fixture
def check(monkeypatch):
    engine = create_engine("sqlite://")
    with engine.begin() as db:
        db.exec_driver_sql("ATTACH DATABASE ':memory:' AS tmi_admin")
        db.exec_driver_sql(
            "CREATE TABLE tmi_admin.pipeline_runs "
            "(id INTEGER PRIMARY KEY, job, partition_dt, status, started_at, is_backfill)"
        )

    commands = []

    @event.listens_for(engine, "before_cursor_execute", retval=True)
    def read_only(db, cursor, statement, parameters, context, many):
        commands.append(statement)
        if statement == "START TRANSACTION READ ONLY":
            cursor.execute("PRAGMA query_only=ON")
            return "BEGIN", parameters
        return statement, parameters

    monkeypatch.setenv("ANALYTICS_DATABASE_URL", "sqlite://")
    monkeypatch.setattr(schedule, "create_engine", lambda url, **kwargs: engine)
    monkeypatch.setattr(schedule, "yesterday", lambda: DAY)

    monkeypatch.setattr(schedule, "utc_hour", lambda: HOUR)

    def run(job, *history, hourly=False):
        with engine.begin() as db:
            for source, day, status, *extra in history:
                started_at, backfill = extra or (None, 0)
                db.execute(
                    text(
                        "INSERT INTO tmi_admin.pipeline_runs "
                        "(job, partition_dt, status, started_at, is_backfill) "
                        "VALUES (:job, :d, :status, :started, :backfill)"
                    ),
                    {
                        "job": source,
                        "d": day.isoformat(),
                        "status": status,
                        "started": started_at.isoformat(" ") if started_at else None,
                        "backfill": backfill,
                    },
                )
        commands.clear()
        result = schedule.main(["--hourly", job] if hourly else [job, DAY.isoformat()])
        assert commands[0] == "START TRANSACTION READ ONLY"
        assert len(commands) > 1
        assert all(sql.startswith("SELECT ") for sql in commands[1:])
        return result

    return run


@pytest.mark.parametrize(
    "job,history",
    [
        ("search_daily", [("lake_daily", PREVIOUS, "success"), ("lake_daily", DAY, "success")]),
        ("search_quality_hourly", [("search_daily", DAY, "success")]),
        ("search_rank_hourly", [("search_daily", DAY, "success")]),
        ("search_reformulations_daily", [("search_daily", DAY, "success")]),
        ("keyword_gap_daily", [("search_daily", DAY, "success"), ("trend_daily", DAY, "success")]),
    ],
)
def test_runs_only_after_latest_required_success(check, job, history):
    source, day, _ = history[0]
    assert (
        check(
            job,
            (job, PREVIOUS, "success"),
            ("search_rank_hourly_recent", DAY, "success"),
            (source, day, "failed"),
            *history,
        )
        == 0
    )


@pytest.mark.parametrize("status", ["running", "failed", "success"])
def test_any_previous_attempt_blocks_same_job_and_partition(check, status):
    assert (
        check(
            "search_rank_hourly",
            ("search_daily", DAY, "success"),
            ("search_rank_hourly", DAY, status),
        )
        == 1
    )


@pytest.mark.parametrize(
    "job,history",
    [
        ("search_daily", [("lake_daily", PREVIOUS, "success")]),
        ("search_daily", [("lake_daily", DAY, "success")]),
        ("search_quality_hourly", [("search_daily", PREVIOUS, "success")]),
        ("search_rank_hourly", [("search_daily", DAY, "success"), ("search_daily", DAY, "failed")]),
        ("search_reformulations_daily", [("search_daily", DAY, "running")]),
        ("keyword_gap_daily", [("search_daily", DAY, "success")]),
        ("keyword_gap_daily", [("trend_daily", DAY, "success")]),
    ],
)
def test_missing_or_unsuccessful_prerequisite_blocks_submission(check, job, history):
    assert check(job, *history) == 1


@pytest.mark.parametrize(
    "args,day",
    [
        ([], DAY),
        (["hourly_tags", DAY.isoformat()], DAY),
        (["rank_recent", DAY.isoformat()], DAY),
        (["--hourly", "search_rank_hourly"], DAY),
        (["--hourly", "content_tag_hourly"], DAY),
        (["--hourly", "search_daily"], DAY),
        (["--hourly", "rank_recent", DAY.isoformat()], DAY),
        (["search_rank_hourly_recent", DAY.isoformat()], DAY),
        (["search_rank_hourly", DAY.isoformat(), "--recent", "2"], DAY),
        (["search_daily", "20261230"], DAY),
        (["search_daily", "2026-12-31"], DAY),
        (["search_daily", "2026-12-30"], date(2026, 12, 31)),
        (["search_daily", "2026-12-29"], PREVIOUS),
    ],
)
def test_invalid_job_or_day_never_queries_db(monkeypatch, args, day):
    monkeypatch.setattr(schedule, "yesterday", lambda: day)
    monkeypatch.setenv("ANALYTICS_DATABASE_URL", "sqlite://")
    monkeypatch.setattr(schedule, "create_engine", lambda *a, **kw: pytest.fail("unexpected SQL"))
    assert schedule.main(args) == 1


def test_kst_midnight_changes_yesterday(monkeypatch):
    class Clock:
        @staticmethod
        def now(zone):
            return instant.astimezone(zone)

    monkeypatch.setattr(schedule, "datetime", Clock)
    instant = datetime(2026, 12, 30, 14, 59, 59, tzinfo=UTC)
    assert schedule.yesterday() == PREVIOUS
    instant += timedelta(seconds=1)
    assert schedule.yesterday() == DAY


def test_midnight_during_query_blocks_submission(check, monkeypatch):
    days = iter([DAY, DAY + timedelta(days=1)])
    monkeypatch.setattr(schedule, "yesterday", lambda: next(days))
    assert check("search_rank_hourly", ("search_daily", DAY, "success")) == 1


@pytest.mark.parametrize("alias,job", HOURLY)
@pytest.mark.parametrize("status", ["running", "failed", "success"])
@pytest.mark.parametrize("offset_ms", [0, 3599999])
def test_current_utc_hour_blocks_any_regular_attempt(check, alias, job, status, offset_ms):
    # 정시와 다음 정시 직전 모두 포함한다. 집계일을 기준으로 걸러서는 안 된다.
    at = HOUR + timedelta(milliseconds=offset_ms)
    assert check(alias, (job, PREVIOUS, status, at, 0), hourly=True) == 1


@pytest.mark.parametrize("alias,job", HOURLY)
def test_other_hours_jobs_and_backfills_do_not_block_regular_attempt(check, alias, job):
    before = HOUR - timedelta(milliseconds=1)
    after = HOUR + timedelta(hours=1)
    result = check(
        alias,
        (job, DAY, "success", before, 0),
        (job, DAY, "running", after, 0),
        (job, DAY, "success", HOUR, 1),
        ("search_rank_hourly", DAY, "success", HOUR, 0),
        (alias, DAY, "success", HOUR, 0),
        hourly=True,
    )
    assert result == 0


def test_hourly_schedules_use_utc_on_both_sides_of_kst_midnight(monkeypatch):
    class Clock:
        @staticmethod
        def now(zone):
            return instant.astimezone(zone)

    monkeypatch.setattr(schedule, "datetime", Clock)
    instant = datetime(2026, 12, 30, 14, 59, 59, tzinfo=UTC)
    assert schedule.utc_hour() == datetime(2026, 12, 30, 14)
    instant += timedelta(seconds=1)
    assert schedule.utc_hour() == datetime(2026, 12, 30, 15)


def test_utc_hour_change_during_query_blocks_submission(check, monkeypatch):
    hours = iter([HOUR, HOUR + timedelta(hours=1)])
    monkeypatch.setattr(schedule, "utc_hour", lambda: next(hours))
    assert check("rank_recent", hourly=True) == 1


@pytest.mark.parametrize("args", [["search_daily", DAY.isoformat()], ["--hourly", "rank_recent"]])
def test_db_failure_does_not_expose_details(monkeypatch, capsys, args):
    monkeypatch.setattr(schedule, "yesterday", lambda: DAY)
    monkeypatch.setenv("ANALYTICS_DATABASE_URL", "invalid-address-for-test")
    assert schedule.main(args) == 1
    monkeypatch.setenv("ANALYTICS_DATABASE_URL", "sqlite://")
    assert schedule.main(args) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == "검색 예약 실행 이력을 조회하지 못했습니다.\n" * 2
