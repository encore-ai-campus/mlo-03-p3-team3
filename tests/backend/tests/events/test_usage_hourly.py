"""관리자 통계 화면의 시간별 이용 집계 (transforms/usage_hourly.py). Spark 없이 저장만 본다."""

import re
from datetime import datetime, timedelta

import pytest
import usage_hourly as usage

from tests.batch import columns, make, rows

HOUR = datetime(2026, 12, 28, 3)
NOW = HOUR + timedelta(minutes=30)
KEYS = {
    "activity_hourly": "bucket_start, metric, dimension",
    "search_hourly": "bucket_start, keyword_id",
    "aggregation_freshness": "pipeline",
}


def counted(kind: str, people: int, **changes) -> dict:
    row = {"kind": kind, "item": 0, "total": people, "people": people, "empty": 0}
    return row | {"bucket": HOUR, "last_at": HOUR + timedelta(minutes=20)} | changes


@pytest.fixture
def db(split_db):
    engine = split_db("tmi_admin")
    with engine.begin() as connection:
        for table, key in KEYS.items():
            make(connection, f"tmi_admin.{table}", key=key)
    return engine


def test_statements_fill_every_column_of_the_installed_tables():
    statements = (usage.SAVE_ACTIVITY, usage.SAVE_SEARCH, usage.SAVE_FRESHNESS)
    for table, statement in zip(KEYS, statements, strict=True):
        named = re.search(rf"tmi_admin\.{table} \((.*?)\)", statement.text)[1].split(", ")
        assert named == columns(table)


def test_the_same_hour_is_replaced_not_added(db):
    usage.save(db, [counted("active_users", 3), counted("sessions", 4)], NOW)
    usage.save(db, [counted("active_users", 5)], NOW)
    saved = {row["metric"]: row["value"] for row in rows(db, "activity_hourly")}
    assert saved == {"active_users": 5, "sessions": 4}


def test_feed_views_are_times_and_the_rest_are_people(db):
    usage.save(db, [counted("feed_views", 3, total=40), counted("active_users", 3, total=9)], NOW)
    saved = {row["metric"]: row["value"] for row in rows(db, "activity_hourly")}
    assert saved == {"feed_views": 40, "active_users": 3}


def test_daily_members_are_written_at_the_hour_of_the_last_event(db):
    usage.save(db, [counted("dau", 7, bucket=None)], NOW)
    later = HOUR + timedelta(hours=2, minutes=1)
    usage.save(db, [counted("dau", 9, bucket=None, last_at=later)], NOW)
    saved = {row["bucket_start"][11:13]: row["value"] for row in rows(db, "activity_hourly")}
    assert saved == {"03": 7, "05": 9}


def test_searches_are_kept_per_keyword_and_the_latest_time_is_returned(db):
    late = HOUR + timedelta(minutes=29)
    first = counted("search", 2, item=11, total=6, empty=1)
    second = counted("search", 1, item=12, last_at=late)
    assert usage.save(db, [first, second], NOW) == late
    saved = {row["keyword_id"]: row for row in rows(db, "search_hourly")}
    assert set(saved) == {11, 12}
    assert (saved[11]["searches"], saved[11]["unique_searchers"], saved[11]["zero_results"]) == (
        6,
        2,
        1,
    )
    assert not rows(db, "activity_hourly")
    assert usage.save(db, [], NOW) is None


def test_quiet_hours_are_not_reported_as_late(db):
    old = NOW - timedelta(hours=5)
    usage.beat(db, old, False, NOW)
    assert rows(db, "aggregation_freshness")[0]["lag_seconds"] == 0
    usage.beat(db, old, True, NOW)
    saved = rows(db, "aggregation_freshness")
    assert [row["lag_seconds"] for row in saved] == [5 * 3600]


def test_behind_is_read_from_the_kafka_progress():
    def progress(left):
        return {"sources": [{"metrics": {"maxOffsetsBehindLatest": left}}]}

    assert usage.is_behind(progress("12"))
    assert not usage.is_behind(progress("0"))
    assert not usage.is_behind(None)


def test_uses_its_own_kafka_group():
    options = usage.kafka_options({"KAFKA_BOOTSTRAP_SERVERS": "kafka:9092"}, usage.GROUP)
    assert options["kafka.group.id"] == "tmi-spark-usage"


def test_backlog_is_read_in_one_batch():
    """나눠 읽으면 시각이 뒤처진 파티션의 기록이 늦은 것으로 보여 버려진다."""
    options = usage.kafka_options({"KAFKA_BOOTSTRAP_SERVERS": "kafka:9092"}, usage.GROUP)
    assert not [name for name in options if name.lower().startswith("maxoffsets")]


def test_recent_members_are_the_last_finished_five_minutes(db):
    started = HOUR - timedelta(hours=1)
    seen = {HOUR: 4, HOUR + timedelta(minutes=5): 6, HOUR + timedelta(minutes=10): 9}

    def recent(minute, second=0):
        usage.save_recent(db, seen, started, HOUR + timedelta(minutes=minute, seconds=second))
        return {row["bucket_start"][11:13]: row["value"] for row in rows(db, "activity_hourly")}

    assert recent(10, 59) == {"03": 4}  # 5~10분은 아직 도착하는 중일 수 있다.
    assert recent(11) == {"03": 6}
    assert recent(22) == {"03": 0}  # 15~20분에는 아무도 없었다.
    assert not seen
    assert recent(66) == {"03": 0, "04": 0}  # 다음 시간의 행에 적는다.


def test_five_minutes_before_the_start_are_unknown_not_zero(db):
    started = HOUR + timedelta(minutes=2)
    usage.save_recent(db, {}, started, HOUR + timedelta(minutes=6))
    assert not rows(db, "activity_hourly")
    usage.save_recent(db, {HOUR: 3}, started, HOUR + timedelta(minutes=6))
    assert [row["value"] for row in rows(db, "activity_hourly")] == [3]
