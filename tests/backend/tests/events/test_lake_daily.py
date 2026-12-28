"""데이터 레이크 (transforms/lake.py, lake_daily.py, mart.py). Spark 없이 정의와 저장만 본다."""

import json
import re
import sys
from datetime import date, timedelta
from pathlib import Path

import pytest
from sqlalchemy import create_engine, event, text

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "data-pipelines/transforms"))
import lake  # noqa: E402
import lake_daily as job  # noqa: E402
import mart  # noqa: E402

DAY = date(2026, 12, 27)
INSTALL = (ROOT / "database/schema/install.sql").read_text(encoding="utf-8")


def contracts() -> dict[tuple[str, int], dict]:
    found = {}
    for path in (ROOT / "contracts/events").glob("*.json"):
        event_ = json.loads(path.read_text(encoding="utf-8"))
        fields = event_["properties"]
        payload = fields["payload"]
        if "$ref" in payload:
            payload = event_["$defs"][payload["$ref"].split("/")[-1]]
        key = fields["event_type"]["const"], fields["schema_version"]["const"]
        found[key] = {"common": set(event_["required"]), "payload": payload}
    return {key: value for key, value in found.items() if not key[0].startswith("message.")}


def columns(table: str) -> str:
    body = INSTALL[INSTALL.index(f"CREATE TABLE `{table}`") :]
    names = re.findall(r"^    `(\w+)`", body[: body.index("PRIMARY KEY")], re.M)
    return ", ".join("id INTEGER PRIMARY KEY" if name == "id" else name for name in names)


@pytest.fixture
def db(tmp_path):
    engine = create_engine("sqlite://")

    @event.listens_for(engine, "connect")
    def attach(connection, _record):
        for name in ("tmi", "tmi_admin"):
            connection.execute(f"ATTACH DATABASE '{(tmp_path / name).as_posix()}.db' AS {name}")

    with engine.begin() as connection:
        connection.execute(text("CREATE TABLE tmi.posts (id INTEGER, created_at)"))
        connection.execute(
            text(
                f"CREATE TABLE tmi_admin.dq_checks ({columns('dq_checks')}, PRIMARY KEY(check_id))"
            )
        )
        connection.execute(
            text(f"CREATE TABLE tmi_admin.dq_check_runs ({columns('dq_check_runs')})")
        )
    yield engine
    engine.dispose()


def test_every_event_in_the_contracts_is_known():
    """채팅을 뺀 모든 이벤트를 받고, 비면 안 되는 값도 계약과 같다."""
    wanted = contracts()
    assert lake.KNOWN.keys() == wanted.keys()
    for key, contract in wanted.items():
        filled = {
            name
            for name, value in contract["payload"]["properties"].items()
            if name in contract["payload"]["required"]
            and {"type": "null"} not in value.get("anyOf", [])
        }
        assert set(lake.KNOWN[key]) == filled, key
        needed = {name for name in lake.required(*key) if not name.startswith("p.")}
        # received_at은 없어도 날짜와 중복을 정할 수 있어 비어 있어도 받는다.
        assert needed == contract["common"] - {
            "event_type",
            "schema_version",
            "payload",
            "received_at",
        }, key


def test_every_payload_column_is_read_and_exists():
    named = {name for names in lake.PAYLOAD.values() for name in names.split()}
    assert named == {
        name for contract in contracts().values() for name in contract["payload"]["properties"]
    }
    for _, wanted in lake.TABLES.values():
        assert set(re.findall(r"\bp\.(\w+)", " ".join(wanted))) <= named


def test_every_event_goes_to_a_table():
    placed = {kind for kinds, _ in lake.TABLES.values() for kind in kinds}
    assert placed == {kind for kind, _ in lake.KNOWN}


def test_text_of_posts_and_comments_is_not_kept():
    for name, (_, wanted) in lake.TABLES.items():
        for column in wanted:
            if re.search(r"p\.(title|content)\b", column):
                assert column.startswith("length("), (name, column)


def test_marts_read_only_columns_of_the_clean_tables():
    for name, (table, condition, user) in mart.ACTS.items():
        kinds, wanted = lake.TABLES[table]
        known = {re.split(r"\.| AS ", column)[-1] for column in wanted}
        assert user in known, name
        used = set(re.findall(r"[a-z_]{4,}", re.sub(r"'[^']*'", "", condition))) - {"true"}
        assert used <= known, name
        assert all(kind in kinds for kind in re.findall(r"'(\w+\.\w+)'", condition)), name
    assert set(mart.ON_POST) < mart.ACTS.keys()
    for rule in mart.FUNNEL.values():
        assert set(re.findall(r"[a-z]+", rule)) - {"true"} <= mart.ACTS.keys()


def test_the_funnel_is_what_the_screen_reads():
    screen = (ROOT / "services/admin/backend/tmi_admin/modules/analytics/retention.py").read_text(
        encoding="utf-8"
    )
    assert set(re.findall(r"funnel_\w+", screen)) == mart.FUNNEL.keys()


def test_only_missing_input_fails_when_it_is_small():
    assert job.passed("DQ-U01", 0.01) and not job.passed("DQ-U01", 0.011)
    assert job.passed("DQ-C03", 1) and not job.passed("DQ-C03", 0)


def test_checks_fit_the_installed_columns():
    for name, check in job.CHECKS.items():
        assert len(check.rule) <= 20 and check.severity in ("warning", "critical"), name


def test_one_result_a_day_and_only_critical_ones_stop_the_marts(db):
    values = dict.fromkeys(job.CHECKS, 0) | {"DQ-C03": 5, "DQ-C01": 2, "DQ-C04": 1}
    assert job.save_checks(db, DAY, values) == ["DQ-C04"]
    assert job.save_checks(db, DAY - timedelta(days=1), values | {"DQ-C04": 0}) == []
    assert job.save_checks(db, DAY, values | {"DQ-C04": 0}) == []
    with db.connect() as connection:
        runs = connection.execute(
            text(
                "SELECT status, COUNT(*) FROM tmi_admin.dq_check_runs "
                "WHERE partition_dt = :day GROUP BY status"
            ),
            {"day": DAY},
        ).all()
        assert dict(tuple(run) for run in runs) == {"pass": len(values) - 1, "fail": 1}
        rules = text("SELECT COUNT(*) FROM tmi_admin.dq_checks")
        assert connection.scalar(rules) == len(job.CHECKS)


def test_the_day_with_no_input_saves_one_critical_failure(db):
    assert job.save_checks(db, DAY, {"DQ-C03": 0}) == ["DQ-C03"]


def test_posts_are_looked_up_by_number_and_korean_day(db):
    start, end = job.bounds(DAY)
    at = start.replace(tzinfo=None)
    rows = [(1, at - timedelta(seconds=1)), (2, at), (3, at + timedelta(days=1))]
    with db.begin() as connection:
        for number, created in rows:
            connection.execute(
                text("INSERT INTO tmi.posts VALUES (:id, :at)"), {"id": number, "at": created}
            )
    assert job.created_in_db(db, "posts", start, end) == {2}
    assert job.missing_in_db(db, "posts", [3, 1, *range(10, 2500)]) == set(range(10, 2500))
    assert job.missing_in_db(db, "posts", []) == set()


def test_days_whose_original_is_gone_are_not_made_again():
    """원본은 30일 치다. 그보다 앞선 날을 늦게 온 기록만으로 다시 만들지 않는다."""
    first = DAY - timedelta(days=29)
    assert job.with_raw({DAY, first, first - timedelta(days=1)}, DAY) == [first, DAY]


def test_backfill_is_written_in_the_run_log(monkeypatch):
    """run_batch.sh가 날짜를 받으면 IS_BACKFILL을 넣는다."""
    run = (ROOT / "data-pipelines/transforms/run_batch.sh").read_text(encoding="utf-8")
    assert "[ $# = 0 ] || export IS_BACKFILL=1" in run
    engine = create_engine("sqlite://")

    @event.listens_for(engine, "connect")
    def attach(connection, _record):
        connection.execute("ATTACH DATABASE ':memory:' AS tmi_admin")

    with engine.begin() as connection:
        connection.execute(
            text(f"CREATE TABLE tmi_admin.pipeline_runs ({columns('pipeline_runs')})")
        )
    for value in (None, "1"):
        if value:
            monkeypatch.setenv("IS_BACKFILL", value)
        with job.recorded(engine, "lake_daily", DAY) as made:
            made["rows"] = 1
    with engine.connect() as connection:
        saved = connection.scalars(
            text("SELECT is_backfill FROM tmi_admin.pipeline_runs ORDER BY id")
        )
        assert [int(value) for value in saved] == [0, 1]
