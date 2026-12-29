from datetime import datetime, timedelta

import pytest
from sqlalchemy.exc import OperationalError

from tests.helpers import set_user
from tmi_admin.modules.analytics import search_freshness as sf
from tmi_admin.modules.analytics.window import period

END = datetime(2026, 12, 29, 8)
HOUR = timedelta(hours=1)
PARAMS = {"from": "2026-12-29T16:40:00+09:00", "to": "2026-12-29T17:40:00+09:00"}


@pytest.fixture
def source(monkeypatch):
    tables = {
        "aggregation_freshness": [
            dict(pipeline="usage_hourly", computed_at=END, lag_seconds=1),
            dict(pipeline="post_surge", computed_at=END - HOUR, lag_seconds=3600),
        ],
        "pipeline_runs": [],
        "trend_keywords_hourly": [],
    }
    for table in ("search_hourly", "search_quality_hourly"):
        tables[table] = [
            dict(bucket_start=END - i * HOUR, pending=1, computed_at=END) for i in [1, 2]
        ]

    def read(db, sql, **params):
        for table, rows in tables.items():
            if "tmi_admin." + table in sql:
                if rows is None:
                    raise OperationalError("", {}, Exception("private"))
                return rows
        raise AssertionError(sql)

    monkeypatch.setattr(sf, "analytics", read)
    return tables


def report(now=END):
    w = period(datetime.fromisoformat(PARAMS["from"]), datetime.fromisoformat(PARAMS["to"]))
    return sf.report(None, w, now)["jobs"]


def test_stream_is_independent_of_common_lag_and_daily_schedule(source):
    jobs = report()
    assert jobs["volume"]["state"] == "provisional"
    assert not jobs["volume"]["comparable"]
    assert jobs["quality"]["state"] == "provisional"
    assert jobs["trend"]["state"] == "missing"
    assert report(END + timedelta(minutes=5))["volume"]["state"] == "delayed"
    assert report(END + timedelta(minutes=5))["quality"]["state"] == "provisional"
    source["aggregation_freshness"].pop(0)
    assert report()["volume"]["state"] == "missing"
    assert report()["volume"]["lag_seconds"] is None


def test_previous_and_final_data_are_required_and_historical_runs_do_not_age(source):
    for row in source["search_quality_hourly"]:
        row["pending"] = 0
    q = report(END + 120 * HOUR)["quality"]
    assert q["state"] == "final" and q["comparable"]
    source["search_quality_hourly"].pop()
    assert not report()["quality"]["comparable"]
    source["search_quality_hourly"] = None
    assert report()["quality"]["state"] == "error"
    assert report()["volume"]["state"] != "error"
    source["aggregation_freshness"].append(dict(pipeline="local_console_demo"))
    assert report()["volume"]["state"] == "demo"


def test_failed_daily_run_and_kst_midnight(source):
    start = datetime(2026, 12, 28, 15)
    source["trend_keywords_hourly"] = [dict(bucket_start=start, pending=0)]
    run = dict(
        job="trend_daily", partition_dt=END.date(), ended_at=END + 12 * HOUR, status="failed"
    )
    source["pipeline_runs"].append(run)
    assert report(END + 13 * HOUR)["trend"]["state"] == "delayed"
    run["status"] = "success"
    trend = report(END + 13 * HOUR)["trend"]
    assert trend["state"] == "final" and trend["as_of"] == "2026-12-29T15:00:00Z"
    assert not trend["comparable"]  # 한 시간과 하루 전체는 비교할 수 없다.


def test_search_endpoint_is_separate(staff_client, engine, source):
    set_user(engine, "tester1", role="analyst")
    url = "/api/admin/freshness"
    original = staff_client.get(url).json()
    result = staff_client.get(url + "/search", params=PARAMS)
    assert result.status_code == 200
    assert result.json()["start"] == "2026-12-29T07:00:00Z"
    assert staff_client.get(url).json() == original
    assert (
        staff_client.get(url + "/search", params=PARAMS | {"to": "2026-12-29T08:01Z"}).status_code
        == 422
    )


@pytest.fixture
def two_days(source):
    # 조회 12월 20~21일과 비교 18~19일은 모두 한국 시간 자정부터 시작한다.
    start = datetime.fromisoformat("2026-12-20T00:00:00+09:00")
    window = period(start, start + 2 * sf.DAY)
    days = [window.previous_start + i * sf.DAY for i in range(4)]
    source["search_hourly"] = [
        dict(bucket_start=day + i * HOUR, pending=0) for day in days for i in range(24)
    ]
    source["trend_keywords_hourly"] = [dict(bucket_start=day, pending=0) for day in days]
    source["pipeline_runs"] = [
        dict(
            job=job,
            partition_dt=(day + sf.KST).date(),
            status="success",
            ended_at=day + sf.DAY + 6 * HOUR,
        )
        for day in days
        for job in ("usage_daily", "trend_daily")
    ]
    return window


@pytest.mark.parametrize(("name", "job"), [("volume", "usage_daily"), ("trend", "trend_daily")])
@pytest.mark.parametrize("missing_day", [19, 21])
def test_each_final_day_needs_its_own_success(source, two_days, name, job, missing_day):
    now = two_days.end + 7 * HOUR
    assert sf.report(None, two_days, now)["jobs"][name]["comparable"]
    source["pipeline_runs"] = [
        run
        for run in source["pipeline_runs"]
        if not (run["job"] == job and run["partition_dt"].day == missing_day)
    ]
    result = sf.report(None, two_days, now)["jobs"][name]
    assert result["previous_state"] == ("missing" if missing_day == 19 else "final")
    assert result["state"] == ("missing" if missing_day == 21 else "final")
    assert not result["comparable"]
    if missing_day == 21:
        assert result["computed_at"] is None and result["lag_seconds"] is None


def test_daily_lag_starts_at_the_delayed_partition_deadline(source, two_days):
    # 20일은 확정. 21일만 잠정이며 다음 날 06:10부터 지연을 센다.
    source["search_hourly"][-1]["pending"] = 1
    now = two_days.end + 7 * HOUR
    beat = source["aggregation_freshness"][0]
    beat.update(computed_at=now, lag_seconds=1)
    result = sf.report(None, two_days, now)["jobs"]["volume"]
    assert result["state"] == "delayed"
    assert result["lag_seconds"] == 50 * 60
    assert result["computed_at"] == sf.iso(now)
    assert not result["comparable"]
    beat.update(computed_at=now - HOUR)
    assert sf.report(None, two_days, now)["jobs"]["volume"]["lag_seconds"] == 3600
    source["aggregation_freshness"].pop(0)
    assert sf.report(None, two_days, now)["jobs"]["volume"]["lag_seconds"] == 50 * 60
