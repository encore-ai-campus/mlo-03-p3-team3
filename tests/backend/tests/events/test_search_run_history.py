"""Grafana 패널에 넣은 조회문 자체를 대상으로 실행 이력과 품질 필터를 확인한다."""

import json
import sqlite3
import sys
from datetime import datetime, timedelta
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[4]
DASHBOARD = ROOT / "infra/monitoring/tmi-search-runs.json"
DAY = "2026-12-27"
sys.path.insert(0, str(ROOT / "data-pipelines/transforms"))
import search_schedule  # noqa: E402


def kst(value, source, target):
    assert (source, target) == ("+00:00", "+09:00")
    if value:
        return str(datetime.fromisoformat(value) + timedelta(hours=9))


@pytest.fixture
def db():
    connection = sqlite3.connect(":memory:")
    connection.row_factory = sqlite3.Row
    connection.create_function("CONVERT_TZ", 3, kst)
    connection.create_function("FIND_IN_SET", 2, lambda key, items: key in items.split(","))
    connection.executescript("""
        ATTACH DATABASE ':memory:' AS tmi_admin;
        CREATE TABLE tmi_admin.pipeline_runs (
            id INTEGER PRIMARY KEY, job, partition_dt, is_backfill, status,
            rows_written, started_at, ended_at
        );
        INSERT INTO tmi_admin.pipeline_runs VALUES
          (1,'usage_daily','2026-12-27',0,'failed',0,'2026-12-27 20:40','2026-12-27 20:41'),
          (2,'usage_daily','2026-12-27',1,'success',0,'2026-12-28 17:30','2026-12-28 17:31'),
          (3,'usage_daily','2026-12-28',0,'failed',0,'2026-12-28 20:40','2026-12-28 20:41'),
          (4,'lake_daily','2026-12-27',0,'running',0,'2026-12-27 20:20',NULL),
          (5,'members_daily','2026-12-27',0,'success',99,'2026-12-27 19:30','2026-12-27 19:31');
        INSERT INTO tmi_admin.pipeline_runs VALUES
          (6,'search_daily','2026-12-28',0,'success',15,'2026-12-28 22:20','2026-12-28 22:21'),
          (7,'search_quality_hourly','2026-12-29',1,'success',4,
           '2026-12-30 07:30','2026-12-30 07:31');
        CREATE TABLE tmi_admin.dq_checks (check_id, severity, affects_metrics);
        CREATE TABLE tmi_admin.dq_check_runs (
            id INTEGER PRIMARY KEY, check_id, partition_dt, status, observed, expected, run_at
        );
        INSERT INTO tmi_admin.dq_checks VALUES
          ('DQ-S08','warning','views,searches'), ('DQ-S01','warning','posts_created');
        INSERT INTO tmi_admin.dq_check_runs
          (check_id, partition_dt, status, observed, expected, run_at) VALUES
          ('DQ-S08','2026-12-27','fail',0.23,0.01,'2026-12-27 20:40'),
          ('DQ-S08','2026-12-28','pass',0,0.01,'2026-12-28 20:40'),
          ('DQ-S01','2026-12-27','fail',0.14,0.01,'2026-12-27 20:40');
        INSERT INTO tmi_admin.dq_check_runs VALUES
          (4,'DQ-S08','2026-12-27','pass',0,0.01,'2026-12-27 21:10');
        PRAGMA query_only=ON;
    """)
    yield connection
    connection.close()


def query(db, panel_id, job=None, status=None, day=DAY):
    dashboard = json.loads(DASHBOARD.read_text("utf-8"))
    panel = next(p for p in dashboard["panels"] if p["id"] == panel_id)
    sql = panel["targets"][0]["rawSql"]
    sql = sql.replace("${day:sqlstring}", f"'{day}'")
    for field, selected in (("job", job), ("status", status)):
        variable = next(v for v in dashboard["templating"]["list"] if v["name"] == field)
        options = [item.split(" : ")[-1] for item in variable["query"].split(",")]
        if selected:
            assert selected in options
            options = [selected]
        sql = sql.replace("${" + field + ":sqlstring}", ",".join(f"'{v}'" for v in options))
    return db.execute(sql).fetchall()


def test_target_day_includes_every_attempt_and_not_the_execution_day(db):
    rows = query(db, 1, "usage_daily")
    assert [row["실행 번호"] for row in rows] == [2, 1]
    assert [row["구분"] for row in rows] == ["재처리", "정기"]
    assert rows[0]["기록 건수"] == 0
    assert rows[0]["시작 (KST)"] == "2026-12-29 02:30:00"
    [failed] = query(db, 1, status="failed")
    assert failed["실행 번호"] == 1 and failed["기록 건수"] is None
    assert failed["최종 상태"] == "success"
    assert failed["마지막 성공 (KST)"] == "2026-12-29 02:31:00"


def test_missing_and_running_are_distinct_from_zero(db):
    rows = query(db, 1)
    assert {r["작업"] for r in rows} == {"lake_daily", "trend_daily", "usage_daily"}
    [missing] = query(db, 1, status="missing")
    assert missing["작업"] == "trend_daily" and missing["실행 번호"] is None
    [running] = query(db, 1, status="running")
    assert running["작업"] == "lake_daily" and running["종료 (KST)"] is None
    assert running["기록 건수"] is None


def test_optional_search_batch_starts_at_first_recorded_partition(db):
    assert not query(db, 1, "search_daily")
    [result] = query(db, 1, "search_daily", day="2026-12-28")
    assert result["기록 건수"] == 15
    [missing] = query(db, 1, "search_daily", day="2026-12-29")
    assert missing["최종 상태"] == "missing"


def test_quality_batch_has_its_own_first_partition(db):
    assert not query(db, 1, "search_quality_hourly", day="2026-12-28")
    [run] = query(db, 1, "search_quality_hourly", day="2026-12-29")
    assert run["기록 건수"] == 4 and run["구분"] == "재처리"
    [missing] = query(db, 1, "search_quality_hourly", day="2026-12-30")
    assert missing["최종 상태"] == "missing"


def test_search_checks_for_selected_partition_only(db):
    latest, row = query(db, 2)
    assert latest["결과"] == row["최근 결과"] == "pass"
    assert row["검사"] == "DQ-S08" and row["결과"] == "fail"


def test_all_gateway_schedules_have_independent_attempts(db):
    jobs = search_schedule.DAILY_JOBS | set(search_schedule.HOURLY_JOBS.values())
    day = search_schedule.FIRST_DAY.isoformat()
    db.execute("PRAGMA query_only=OFF")
    for job in sorted(jobs):
        db.execute(
            "INSERT INTO tmi_admin.pipeline_runs (job, partition_dt, is_backfill, status, "
            "rows_written, started_at) VALUES (?, ?, 0, 'failed', 0, '2026-12-30 23:00')",
            (job, day),
        )
    db.execute("""
        INSERT INTO tmi_admin.pipeline_runs (job, partition_dt, is_backfill, status,
            rows_written, started_at, ended_at) VALUES
          ('search_rank_hourly','2026-12-30',1,'success',0,'2026-12-31 00:00','2026-12-31 00:02')
    """)
    db.execute("PRAGMA query_only=ON")

    dashboard = json.loads(DASHBOARD.read_text("utf-8"))
    variables = {v["name"]: v for v in dashboard["templating"]["list"]}
    assert [(opt["text"], opt["value"]) for opt in variables["job"]["options"]] == [
        (item.split(" : ")[0], item.split(" : ")[-1])
        for item in variables["job"]["query"].split(",")
    ]
    names = {job: name for name, job in search_schedule.HOURLY_JOBS.items()}
    for job in jobs:
        assert f"'{job}'" in variables["day"]["query"]
        [failed] = query(db, 1, job, "failed", day)
        assert failed["작업"] == names.get(job, job)
        assert failed["최종 상태"] == ("success" if job == "search_rank_hourly" else "failed")
        assert failed["기록 건수"] is None
    [recovered] = query(db, 1, "search_rank_hourly", "success", day)
    assert recovered["기록 건수"] == 0 and recovered["구분"] == "재처리"
    assert recovered["시작 (KST)"] == "2026-12-31 09:00:00"


def test_first_scheduled_day_shows_unrun_jobs_but_not_before(db):
    first = search_schedule.FIRST_DAY
    jobs = search_schedule.DAILY_JOBS | set(search_schedule.HOURLY_JOBS.values())
    for job in jobs - {"search_daily", "search_quality_hourly"}:
        assert not query(db, 1, job, day=str(first - timedelta(days=1)))
        [missing] = query(db, 1, job, day=str(first))
        assert missing["시도 상태"] == "missing"
        assert missing["기록 건수"] is None


def test_conversion_appears_only_after_its_first_run(db):
    job = "search_conversion_hourly"
    db.execute("PRAGMA query_only=OFF")
    db.execute(
        "INSERT INTO tmi_admin.pipeline_runs VALUES "
        "(10, ?, '2027-01-01', 0, 'success', 1152, '2027-01-02 00:01', '2027-01-02 00:02')",
        (job,),
    )
    db.execute("PRAGMA query_only=ON")
    assert not query(db, 1, job, day="2026-12-31")
    [ok] = query(db, 1, job, day="2027-01-01")
    assert ok["기록 건수"] == 1152
    [after] = query(db, 1, job, day="2027-01-02")
    assert after["최종 상태"] == "missing"
