"""DAU·WAU·MAU와 재방문율 (transforms/members_daily.py). Spark 없이 날짜 계산과 저장만 본다."""

import re
import sys
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import create_engine, event, text

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "data-pipelines/transforms"))
import members_daily as members  # noqa: E402

DAY = date(2026, 12, 27)
INSTALL = (ROOT / "database/schema/install.sql").read_text(encoding="utf-8")
KEYS = {
    "activity_hourly": "bucket_start, metric, dimension",
    "retention_cohort": "cohort_date, day_n",
}


def columns(table: str) -> list[str]:
    body = INSTALL[INSTALL.index(f"CREATE TABLE `{table}`") :]
    return re.findall(r"^    `(\w+)`", body[: body.index("PRIMARY KEY")], re.M)


@pytest.fixture
def db(tmp_path):
    engine = create_engine("sqlite://")

    @event.listens_for(engine, "connect")
    def attach(connection, _record):
        for name in ("tmi", "tmi_admin"):
            connection.execute(f"ATTACH DATABASE '{(tmp_path / name).as_posix()}.db' AS {name}")

    with engine.begin() as connection:
        connection.execute(text("CREATE TABLE tmi.users (id INTEGER, role, created_at)"))
        for table, key in KEYS.items():
            names = ", ".join(columns(table))
            connection.execute(
                text(f"CREATE TABLE tmi_admin.{table} ({names}, PRIMARY KEY ({key}))")
            )
    yield engine
    engine.dispose()


def join(engine, *people: tuple[int, str, datetime]) -> None:
    with engine.begin() as connection:
        connection.execute(
            text("INSERT INTO tmi.users VALUES (:id, :role, :at)"),
            [{"id": number, "role": role, "at": at} for number, role, at in people],
        )


def rows(engine, table: str) -> list[dict]:
    with engine.connect() as connection:
        found = connection.execute(text(f"SELECT * FROM tmi_admin.{table}")).mappings()
        return [dict(row) for row in found]


def test_statements_fill_every_column_of_the_installed_tables():
    statements = (members.SAVE_ACTIVITY, members.SAVE_RETENTION)
    for table, statement in zip(KEYS, statements, strict=True):
        named = re.search(rf"tmi_admin\.{table} \((.*?)\)", statement.text)[1].split(", ")
        assert named == columns(table)


def test_windows_include_the_day_itself():
    assert members.window(DAY, 1) == [DAY]
    assert members.window(DAY, 7)[-1] == date(2026, 12, 21)
    assert members.window(DAY, 30)[-1] == date(2026, 11, 28)


def test_a_day_is_read_again_only_while_kafka_still_has_all_of_it():
    begins = datetime(2026, 12, 26, 15)  # 한국 시간 27일 0시
    assert members.readable(DAY, begins + timedelta(days=5, hours=23))
    assert not members.readable(DAY, begins + timedelta(days=6))


def test_returning_members_are_counted_by_the_korean_day_they_joined(db):
    joined = datetime(2026, 12, 25, 15)  # 한국 시간 26일 0시. D1 대상의 첫 순간
    join(
        db,
        (1, "member", joined),
        (2, "member", joined + timedelta(hours=23, minutes=59)),
        (3, "member", joined - timedelta(seconds=1)),  # 25일 가입
        (4, "member", joined + timedelta(days=1)),  # 27일 가입
        (5, "admin", joined),
        (6, "member", joined - timedelta(days=6)),  # 20일 가입. D7
    )
    assert members.returned(db, DAY, {1, 3, 4, 5}) == [
        {"joined": date(2026, 12, 26), "day_n": 1, "size": 2, "kept": 1},
        {"joined": date(2026, 12, 20), "day_n": 7, "size": 1, "kept": 0},
    ]


def test_saved_at_the_last_hour_of_the_korean_day_and_replaced_when_run_again(db):
    cohort = {"joined": date(2026, 12, 26), "day_n": 1, "size": 2, "kept": 1}
    counts = {"dau": (3, True), "wau": (5, True), "mau": (9, False)}
    assert members.save(db, DAY, counts, [cohort]) == 4
    assert members.save(db, DAY, counts | {"dau": (4, True)}, [cohort | {"kept": 2}]) == 4
    saved = {row["metric"]: row for row in rows(db, "activity_hourly")}
    assert {name: row["value"] for name, row in saved.items()} == {"dau": 4, "wau": 5, "mau": 9}
    assert [bool(saved[name]["is_provisional"]) for name in counts] == [False, False, True]
    last_hour = datetime.fromisoformat(saved["dau"]["bucket_start"]).replace(tzinfo=UTC)
    assert last_hour == datetime(2026, 12, 27, 14, tzinfo=UTC)
    assert [(row["retained"], row["is_final"]) for row in rows(db, "retention_cohort")] == [(2, 1)]


def test_no_cohort_is_written_for_a_day_nobody_joined(db):
    assert members.returned(db, DAY, {1}) == []
    assert members.save(db, DAY, {"dau": (1, True)}, []) == 1
    assert not rows(db, "retention_cohort")
