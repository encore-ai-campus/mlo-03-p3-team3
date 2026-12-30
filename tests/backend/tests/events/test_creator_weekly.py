"""작성자 주간 배치(transforms/creator_weekly.py)의 제재 기록 사본.

실제로 사본을 뜨는 시험은 pyspark 3.5.8과 Java 17이 있을 때만 돈다. CI에는 없어 건너뛴다.
"""

import json
import re
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import create_engine, event, text

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "data-pipelines/transforms"))
import creator_weekly as job  # noqa: E402
import lake  # noqa: E402
from daily import bounds  # noqa: E402

DAY = date(2026, 12, 27)  # 일요일
INSTALL = (ROOT / "database/schema/install.sql").read_text(encoding="utf-8")


def columns(table: str) -> list[str]:
    body = INSTALL[INSTALL.index(f"CREATE TABLE `{table}`") :]
    return re.findall(r"^    `(\w+)`", body[: body.index("PRIMARY KEY")], re.M)


def kst(day: date, hour: float) -> str:
    return str(bounds(day)[0].replace(tzinfo=None) + timedelta(hours=hour))


@pytest.fixture
def db(tmp_path):
    """설치 SQL과 열이 같은 DB. 없는 열을 읽으면 여기서 실패한다."""
    engine = create_engine("sqlite://")

    @event.listens_for(engine, "connect")
    def attach(connection, _record):
        path = (tmp_path / "tmi_admin").as_posix()
        connection.execute(f"ATTACH DATABASE '{path}.db' AS tmi_admin")

    listed = ", ".join(columns("moderation_actions"))
    with engine.begin() as connection:
        connection.execute(text(f"CREATE TABLE tmi_admin.moderation_actions ({listed})"))
    yield engine
    engine.dispose()


def act(db, number: int, at: str, kind: str = "hide", target: str = "post") -> None:
    with db.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO tmi_admin.moderation_actions (id, action_type, target_type, "
                "target_id, reason, operator_id, idempotency_key, created_at) "
                "VALUES (:id, :kind, :target, 5, '욕설', 1, :key, :at)"
            ),
            {"id": number, "kind": kind, "target": target, "key": f"k{number}", "at": at},
        )


def test_only_the_columns_the_report_needs_are_read():
    schema, query = job.COPY
    names = [column.split()[0] for column in schema.split(", ")]
    assert names == ["id", "action_type", "target_type", "target_id", "created_at"]
    assert set(names) <= set(columns("moderation_actions"))
    assert not re.search(r"reason|operator|idempotency|expires|incident", query)


def test_the_copy_is_registered_to_this_job():
    tables = json.loads((ROOT / "contracts/lake/tables.json").read_text(encoding="utf-8"))
    table = tables["raw.db_moderation_actions"]
    assert (table["job"], table["status"], table["key"]) == (job.JOB, "built", ["id"])
    assert job.ACTIONS == "raw/db_moderation_actions"


# ---- Spark ----


@pytest.fixture(scope="module")
def spark():
    pytest.importorskip("pyspark")
    made = job.session("test-creator-weekly")
    made.sparkContext.setLogLevel("ERROR")
    yield made
    made.stop()


@pytest.fixture
def store(spark, tmp_path) -> lake.Lake:
    return lake.Lake(spark, (tmp_path / "lake").as_uri())


def ids(store, day: date) -> set[int]:
    return {row.id for row in store.read(job.ACTIONS, [day]).collect()}


def test_each_action_is_in_the_korean_day_it_was_taken(spark, store, db):
    act(db, 1, kst(DAY, 0))  # 일요일 00:00 KST
    act(db, 2, kst(DAY, 23.99), kind="suspend", target="user")
    act(db, 3, kst(DAY, 24))  # 월요일 00:00 KST는 다음 날
    act(db, 4, kst(DAY - timedelta(days=6), 12), kind="warn", target="comment")

    assert job.run_day(spark, store, db, DAY) == {job.ACTIONS: 2}
    assert ids(store, DAY) == {1, 2}
    assert ids(store, DAY - timedelta(days=6)) == {4}
    for n in range(1, 6):  # 조치가 없는 날도 빈 사본이 있어 다 뜬 것을 안다
        assert store.has(job.ACTIONS, DAY - timedelta(days=n))
    row = store.read(job.ACTIONS, [DAY]).where("id = 2").first().asDict()
    assert (row["action_type"], row["target_type"], row["target_id"]) == ("suspend", "user", 5)
    assert row["created_at"] == datetime(2026, 12, 27, 14, 59, 24)
    assert not {"reason", "operator_id", "idempotency_key"} & set(row)


def test_a_finished_day_never_changes_and_a_missed_day_is_filled(spark, store, db):
    act(db, 1, kst(DAY - timedelta(days=1), 9))
    job.run_day(spark, store, db, DAY - timedelta(days=1))
    act(db, 2, kst(DAY - timedelta(days=1), 10))  # 이미 뜬 날에 늦게 들어온 행
    act(db, 3, kst(DAY, 9))

    assert job.run_day(spark, store, db, DAY) == {job.ACTIONS: 1}
    assert ids(store, DAY - timedelta(days=1)) == {1}
    assert ids(store, DAY) == {3}
