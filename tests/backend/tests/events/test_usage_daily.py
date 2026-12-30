"""시간별 이용의 확정값과 스트리밍에서 함께 쓰는 검색 기준을 검증한다."""

import json
import re
import sys
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import create_engine, event, text

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "data-pipelines/transforms"))
import usage_daily as daily  # noqa: E402
import usage_hourly as hourly  # noqa: E402
from ad_mart import session  # noqa: E402
from daily import FAKE_IDS  # noqa: E402

DAY = date(2026, 12, 28)
FIRST = datetime(2026, 12, 27, 15)  # 한국 시간 28일 0시
NEXT = FIRST + timedelta(days=1)
NOW = datetime(2026, 12, 28, 20, 40)
INSTALL = (ROOT / "database/schema/install.sql").read_text(encoding="utf-8")
KEYS = {
    "activity_hourly": "bucket_start, metric, dimension",
    "search_hourly": "bucket_start, keyword_id",
}


def columns(table: str) -> list[str]:
    body = INSTALL[INSTALL.index(f"CREATE TABLE `{table}`") :]
    return re.findall(r"^    `(\w+)`", body[: body.index("PRIMARY KEY")], re.M)


def counted(kind: str, total: int, people: int = 1, **changes) -> dict:
    row = {"kind": kind, "item": 0, "total": total, "people": people, "empty": 0}
    return row | {"bucket": FIRST, "last_at": FIRST} | changes


@pytest.fixture
def db(tmp_path):
    engine = create_engine("sqlite://")
    path = (tmp_path / "analytics.db").as_posix()

    @event.listens_for(engine, "connect")
    def attach(connection, _record):
        connection.execute(f"ATTACH DATABASE '{path}' AS tmi_admin")

    with engine.begin() as connection:
        for table, key in KEYS.items():
            names = ", ".join(columns(table))
            connection.execute(
                text(f"CREATE TABLE tmi_admin.{table} ({names}, PRIMARY KEY ({key}))")
            )
    yield engine
    engine.dispose()


def saved(engine) -> dict[tuple, tuple]:
    query = (
        "SELECT bucket_start, metric, value, is_provisional FROM tmi_admin.activity_hourly "
        "UNION ALL "
        "SELECT bucket_start, keyword_id, searches, is_provisional FROM tmi_admin.search_hourly"
    )
    with engine.connect() as connection:
        found = connection.execute(text(query)).all()
    return {(at[8:13], name): (value, bool(kept)) for at, name, value, kept in found}


def test_every_column_of_the_installed_tables_is_filled():
    assert list(daily.ACTIVITY) == columns("activity_hourly")
    assert list(daily.SEARCHES) == columns("search_hourly")


@pytest.fixture
def spark():
    pytest.importorskip("pyspark")
    created = session("usage-search-test")
    yield created
    created.stop()


def test_search_excludes_test_members_without_a_session_but_keeps_guests(spark):
    at = datetime(2020, 1, 1, tzinfo=UTC)
    records = []
    for index, member in enumerate((None, FAKE_IDS - 1, FAKE_IDS, FAKE_IDS + 1)):
        event = {
            "event_id": str(index),
            "event_type": "search.completed",
            "occurred_at": at.isoformat(),
            "payload": {"user_id": member, "keyword_id": 7, "result_count": int(index == 1)},
        }
        records.append((at, json.dumps(event)))
    messages = spark.createDataFrame(records, "timestamp TIMESTAMP, value STRING")
    places = hourly.places_of(hourly.events_in(messages))
    searches = places.where("kind = 'search'").collect()
    assert {r.who for r in searches} == {None, str(FAKE_IDS - 1)}
    totals = {r["kind"]: r for r in daily.count(messages, at.date())}
    row = totals["search"]
    assert (row["total"], row["people"], row["empty"]) == (2, 1, 1)
    # 시험 회원 번호 검사는 검색 수에만 적용한다.
    assert totals["active_users"]["people"] == 3


def test_stream_replay_preserves_final_values_for_the_same_hour(db):
    daily.save(db, DAY, [counted("active_users", 3, 3), counted("search", 3, item=7)], NOW)
    hourly.save(
        db,
        [counted("active_users", 9, 9), counted("search", 9, item=7), counted("search", 2, item=8)],
        NOW,
    )
    assert saved(db) == {
        ("27 15", "active_users"): (3, False),
        ("27 15", 7): (3, False),
        ("27 15", 8): (2, True),
    }


def test_the_day_becomes_final_and_other_rows_stay(db):
    hourly.save(
        db,
        [
            counted("active_users", 9, 3),
            counted("sessions", 9, 4, bucket=FIRST + timedelta(hours=5)),  # 다시 세면 없는 시간
            counted("dau", 9, 3),
            counted("search", 2, item=7),
            counted("search", 2, item=8),  # 다시 세면 없는 검색어
            counted("active_users", 1, 1, bucket=NEXT, last_at=NEXT),
            counted("search", 1, item=7, bucket=NEXT, last_at=NEXT),
        ],
        NOW,
    )
    daily.save(
        db, DAY, [counted("active_users", 12, 5), counted("search", 3, item=7, empty=1)], NOW
    )
    assert saved(db) == {
        ("27 15", "active_users"): (5, False),
        ("27 15", "dau"): (3, True),  # members_daily가 확정한다.
        ("27 15", 7): (3, False),
        ("28 15", "active_users"): (1, True),
        ("28 15", 7): (1, True),
    }


def test_the_larger_gap_of_views_and_searches_is_reported(db):
    before = [counted("feed_views", 85), counted("search", 98, item=7)]
    after = [counted("feed_views", 100), counted("search", 100, item=7)]
    hourly.save(db, before, NOW)
    assert daily.save(db, DAY, after, NOW) == pytest.approx(0.15)


def test_final_values_are_not_compared_again(db):
    """다시 돌려도 처음 찾은 차이가 통과로 바뀌지 않는다."""
    hourly.save(db, [counted("feed_views", 85), counted("search", 98, item=7)], NOW)
    after = [counted("feed_views", 100), counted("search", 100, item=7)]
    daily.save(db, DAY, after, NOW)
    assert daily.save(db, DAY, after, NOW) is None


def test_a_day_the_stream_missed_is_a_full_gap(db):
    assert daily.save(db, DAY, [counted("feed_views", 100)], NOW) == 1
    assert saved(db) == {("27 15", "feed_views"): (100, False)}
