"""#468 범위별 검색 전환은 회원별 경로와 검색어를 반환하지 않는다."""

from datetime import datetime

import pytest

from tests.helpers import set_user
from tmi_admin.modules.analytics import search_conversion as flow

PATH = "/api/admin/keywords/conversion"
PARAMS = {"from": "2026-12-30T14:00Z", "to": "2026-12-30T15:00Z"}


def sample(*, members=10, pending=False, views=1, reactions=1):
    values = dict(
        searches=10,
        results=8,
        clicked=4,
        posts=2,
        views=views,
        reactions=reactions,
        members=members,
        ms_under_100=1,
        ms_100_299=2,
        ms_300_499=2,
        ms_500_plus=5,
        ms_unknown=0,
    )
    return [
        dict(metric=f"search_flow_{key}", total=value, minimum=value, hours=1, pending=pending)
        for key, value in values.items()
    ]


@pytest.mark.parametrize("role", ["admin", "analyst"])
def test_report_compares_complete_hours_and_hides_paths(staff_client, engine, monkeypatch, role):
    set_user(engine, "tester1", role=role)

    def read(db, sql, *, start, end, dimension, **params):
        assert dimension == "search_all"
        assert params["expected"] == 1152
        assert end.minute == start.minute == 0
        return sample() if start == datetime(2026, 12, 30, 14) else sample(members=4)

    monkeypatch.setattr(flow, "analytics", read)
    response = staff_client.get(PATH, params=PARAMS)
    assert response.status_code == 200
    assert not any(
        key in response.text for key in ("user_id", "keyword_id", "search_id", "post_id")
    )
    out = response.json()
    assert out["previous"]["state"] == "protected"
    assert "stages" not in out["previous"]
    current = out["current"]
    assert [r["count"] for r in current["stages"]] == [10, 8, 2, 1, 1]
    assert [r["rate"] for r in current["stages"]] == [None, 80, 25, None, 100]
    assert [r["lost"] for r in current["stages"]] == [None, 2, 6, None, 0]
    assert current["click_rate"] == 50 and current["unmeasured"] == 1
    assert sum(current["latency"].values()) == 10


def test_missing_pending_and_unmeasured_views_are_distinct():
    assert flow.summarize([], 1)["state"] == "missing"
    assert flow.summarize(sample()[:-1], 1)["state"] == "missing"
    pending = flow.summarize(sample(pending=True), 1)
    assert pending["state"] == "provisional" and pending["click_rate"] is None
    assert all(row["rate"] is None and row["lost"] is None for row in pending["stages"])
    no_views = flow.summarize(sample(views=0, reactions=0), 2)
    assert no_views["state"] == "partial" and no_views["unmeasured"] == 2
    assert all(row["count"] is None for row in no_views["stages"][-2:])
    empty = flow.summarize([row | {"total": 0, "minimum": 0} for row in sample()], 1)
    assert empty["click_rate"] is None and empty["stages"][0]["count"] == 0


def test_requires_authorized_role_and_known_scope(staff_client, engine):
    set_user(engine, "tester1", role="operator")
    assert staff_client.get(PATH, params=PARAMS).status_code == 403
    set_user(engine, "tester1", role="analyst")
    assert staff_client.get(PATH, params=PARAMS | {"scope": "private"}).status_code == 422
    assert staff_client.get(PATH, params=PARAMS | {"to": "2026-12-30T14:30Z"}).status_code == 422


def insert_hour(db, hour, rows):
    db.executemany(
        "INSERT INTO tmi_admin.activity_hourly VALUES (?, ?, 'search_all', ?, ?)",
        [(f"2026-12-30 {hour}:00:00", row["metric"], row["total"], row["pending"]) for row in rows],
    )


@pytest.fixture
def conversion_query():
    import sqlite3

    # 날짜 변환 함수만 SQLite 문법으로 바꾸고 MariaDB용 집계 쿼리를 그대로 실행한다.
    query = flow.TOTALS.replace(
        "DATE(a.bucket_start + INTERVAL 9 HOUR)", "DATE(a.bucket_start, '+9 hours')"
    )
    params = {
        "first": "2026-12-30",
        "last": "2026-12-30",
        "start": "2026-12-30 14:00:00",
        "end": "2026-12-30 15:00:00",
        "dimension": "search_all",
        "expected": 1152,
    }
    with sqlite3.connect(":memory:") as db:
        db.row_factory = sqlite3.Row
        db.executescript("""
            ATTACH DATABASE ':memory:' AS tmi_admin;
            CREATE TABLE tmi_admin.pipeline_runs (id INTEGER PRIMARY KEY, partition_dt, job,
              status, started_at, rows_written);
            CREATE TABLE tmi_admin.dq_check_runs (id INTEGER PRIMARY KEY, partition_dt,
              check_id, status, run_at);
            CREATE TABLE tmi_admin.activity_hourly (bucket_start, metric, dimension, value,
              is_provisional, PRIMARY KEY(bucket_start, metric, dimension));
            INSERT INTO tmi_admin.pipeline_runs
              VALUES (1,'2026-12-30','search_daily','success',10,10),
                     (2,'2026-12-30','search_conversion_hourly','success',11,1152);
            INSERT INTO tmi_admin.dq_check_runs VALUES (1,'2026-12-30','DQ-C08','pass',11);
        """)
        yield db, query, params
    db.close()


def test_query_requires_current_gold_checks_and_successful_output(conversion_query):
    db, query, params = conversion_query
    insert_hour(db, 14, sample())
    assert db.execute(query, params).fetchone() is None
    for status, at, visible in [
        ("pass", 9, False),
        ("pass", 10, True),
        ("fail", 11, False),
        ("pass", 12, True),
    ]:
        db.execute(
            "INSERT INTO tmi_admin.dq_check_runs VALUES (NULL,'2026-12-30','DQ-U08',?,?)",
            (status, at),
        )
        assert bool(db.execute(query, params).fetchone()) is visible
    db.execute("UPDATE tmi_admin.pipeline_runs SET rows_written=1 WHERE id=2")
    assert db.execute(query, params).fetchone() is None
    db.execute("UPDATE tmi_admin.pipeline_runs SET status='failed', rows_written=1152 WHERE id=2")
    assert db.execute(query, params).fetchone() is None


def period(conversion_query, hours):
    db, query, params = conversion_query
    db.execute("INSERT INTO tmi_admin.dq_check_runs VALUES (NULL,'2026-12-30','DQ-U08','pass',12)")
    for index, rows in enumerate(hours):
        insert_hour(db, 14 - index, rows)
    start = f"2026-12-30 {15 - len(hours)}:00:00"
    return flow.summarize(db.execute(query, params | {"start": start}).fetchall(), len(hours))


@pytest.mark.parametrize("members", [0, 1, 4])
def test_a_day_with_one_small_nonempty_hour_stays_protected(conversion_query, members):
    # 긴 기간에서 공개된 한 시간을 빼도 소수 구간의 클릭·열람 기록이 드러나지 않아야 한다.
    out = period(conversion_query, [sample(members=5), sample(members=members)])
    assert out == {"state": "protected", "hours": 2}


def test_empty_hours_are_counted_without_triggering_protection(conversion_query):
    empty = [row | {"total": 0} for row in sample()]
    out = period(conversion_query, [sample(members=5), empty])
    assert out["state"] == "final" and out["hours"] == 2
    assert out["stages"][0]["count"] == 10


@pytest.mark.parametrize("has_complete_hour", [False, True])
def test_only_hours_with_all_metrics_contribute(conversion_query, has_complete_hour):
    # 지표별 행 수는 같지만 분자와 분모의 시간이 다른 경우다.
    hours = [sample()[:2], [row | {"total": row["total"] * 10} for row in sample()[2:]]]
    if has_complete_hour:
        hours.append(sample())
    out = period(conversion_query, hours)
    if has_complete_hour:
        assert out["state"] == "partial" and out["hours"] == 1
        assert out["click_rate"] == 50 and out["stages"][2]["lost"] == 6
    else:
        assert out == {"state": "missing", "hours": 0}
