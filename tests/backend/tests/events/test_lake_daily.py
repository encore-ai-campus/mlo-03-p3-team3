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
import quality  # noqa: E402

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
        connection.execute(
            text("CREATE TABLE tmi.posts (id INTEGER, created_at, status, updated_at, deleted_at)")
        )
        connection.execute(text("CREATE TABLE tmi.comments (id INTEGER, created_at, deleted_at)"))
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
            and value.get("type") != "null"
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


def test_only_first_results_count_as_searches():
    # 같은 검색에서 탭을 바꾸고 여러 결과를 열어도 searches에는 한 건만 넣는다.
    assert lake.TABLES["searches"][0] == ("search.completed",)
    assert job.KEYS["searches"] == "search_id"
    assert lake.TABLES["search_results"][0] == ("search.served",)
    assert job.KEYS["search_results"] == "event_id, rank"
    for name, kind in (
        ("search_refinements", "search.refined"),
        ("search_clicks", "search.result_clicked"),
    ):
        kinds, fields = lake.TABLES[name]
        assert kinds == (kind,)
        assert {"event_id", "p.search_id", "p.sort", "p.scope AS search_scope"} <= set(fields)
        assert job.KEYS.get(name, "event_id") == "event_id"
    assert {"p.object_type", "p.object_id", "p.rank"} <= set(lake.TABLES["search_clicks"][1])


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


def test_search_history_is_kept_and_only_critical_checks_stop_the_marts(db):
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
        history = sum("searches" in check.affects.split(",") for check in job.CHECKS.values())
        assert dict(tuple(run) for run in runs) == {"pass": len(values) - 1 + history, "fail": 1}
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
                text("INSERT INTO tmi.posts (id, created_at, status) VALUES (:id, :at, 'active')"),
                {"id": number, "at": created},
            )
        # 광고의 반응을 모으는 글은 이벤트를 남기지 않는다.
        connection.execute(
            text("INSERT INTO tmi.posts (id, created_at, status) VALUES (4, :at, 'ad')"), {"at": at}
        )
    assert job.created_in_db(db, "posts", start, end) == {2}
    assert job.missing_in_db(db, "tmi.posts", [3, 1, *range(10, 2500)]) == set(range(10, 2500))
    assert job.missing_in_db(db, "tmi.posts", []) == set()


def test_every_rule_that_is_measured_is_described():
    measured = {rule for rule, *_ in quality.MARKS + quality.REFERENCES}
    described = (ROOT / "data-pipelines/transforms/LAKE_DAILY.md").read_text(encoding="utf-8")
    assert measured < job.CHECKS.keys()
    for name in job.CHECKS:
        assert name in described or name.replace("DQ-", "") in described, name


def test_rules_look_only_at_columns_of_the_clean_tables():
    def known(table):
        columns_ = lake.EVENTS if table == "events" else lake.TABLES[table][1]
        last = (re.split(r"\.| AS ", column)[-1] for column in columns_)
        return {name for names in last for name in names.strip("()").split(", ")}

    for rule, table, column, condition in quality.MARKS:
        used = set(re.findall(r"[a-z_]{4,}", re.sub(r"'[^']*'", "", condition)))
        assert {column, "event_id"} | used <= known(table), rule
    for rule, _, table, column in quality.REFERENCES:
        assert column in known(table), rule
    people = {(table, column) for rule, _, table, column in quality.REFERENCES if rule == "DQ-R04"}
    assert {("post_exposures", "user_id"), ("relations", "target_user_id")} < people
    assert ("post_changes", "author_id") in people


def test_known_codes_are_the_ones_in_the_contracts():
    """화면이나 서버가 새 값을 보내기 시작하면 여기서 먼저 안다."""
    names = {
        "scope": "search_scope",
        "type": "action_type",
        "candidate_sources": "candidate_source",
    }
    allowed: dict[str, set[str]] = {}
    for table in quality.CODES.values():
        for column, values in table.items():
            allowed.setdefault(column, set()).update(values)
    sent: dict[str, set[str]] = {}
    for path in (ROOT / "contracts/events").glob("*.json"):
        contract = json.loads(path.read_text(encoding="utf-8"))
        for found in [contract, *contract.get("$defs", {}).values()]:
            for name, value in found.get("properties", {}).items():
                for option in [value, *value.get("anyOf", [])]:
                    if "$ref" in option:
                        option = contract["$defs"][option["$ref"].split("/")[-1]]
                    codes = option.get("items", option).get("enum", ())
                    sent.setdefault(names.get(name, name), set()).update(codes)
    for column, values in sent.items():
        if values and column in allowed:
            assert values <= allowed[column], column
    assert sent["candidate_source"] == allowed["candidate_source"]
    assert sent["surface"] == allowed["surface"] and sent["exit_reason"] == allowed["exit_reason"]


def test_a_day_much_bigger_or_smaller_than_the_week_is_found():
    def sizes(today, usual=1000, days=7):
        past = {(DAY - timedelta(days=back), "a"): usual for back in range(1, days + 1)}
        return past | ({(DAY, "a"): today} if today else {})

    assert quality.volume(sizes(1000), DAY) == 1
    assert quality.volume(sizes(4000), DAY) == 4 and quality.volume(sizes(250), DAY) == 4
    assert quality.volume(sizes(0), DAY) == 1000  # 그 토픽만 끊겼다.
    # 견줄 날이 적거나 원래 적게 오는 토픽은 판단하지 않는다.
    assert quality.volume(sizes(9000, days=2), DAY) is None
    assert quality.volume(sizes(9000, usual=20), DAY) is None
    # 많이 오는 토픽이 그대로여도 다른 토픽이 끊긴 것을 찾는다.
    both = sizes(1000) | {(day, "b"): 200 for day, _ in sizes(1000) if day != DAY}
    assert quality.volume(both, DAY) == 200


def test_a_post_changed_after_the_last_event_is_not_compared(db):
    end = job.bounds(DAY)[1]
    before, after = (end + timedelta(hours=hours) for hours in (-2, 2))
    rows = [(1, "active", before), (2, "hidden", before), (3, "deleted", after), (4, "ad", before)]
    with db.begin() as connection:
        for number, status, at in rows:
            connection.execute(
                text("INSERT INTO tmi.posts (id, status, updated_at) VALUES (:id, :status, :at)"),
                {"id": number, "status": status, "at": at.replace(tzinfo=None)},
            )
    last = {1: "active", 2: "active", 3: "active", 99: "active"}
    assert quality.changed_status(db, last, end) == {2: "active"}
    assert quality.changed_status(db, {}, end) == {}


def test_a_check_that_cannot_be_measured_does_not_stop_the_marts(db):
    def broken():
        with db.connect() as connection:
            return connection.scalar(text("SELECT id FROM tmi.not_there"))

    assert quality.tried("DQ-R03", broken) is None
    assert job.save_checks(db, DAY, {"DQ-C03": 5, "DQ-R03": None}) == []
    with db.connect() as connection:
        saved = connection.execute(
            text("SELECT check_id, status, observed FROM tmi_admin.dq_check_runs ORDER BY check_id")
        ).all()
    assert [tuple(row) for row in saved] == [("DQ-C03", "pass", 5), ("DQ-R03", "error", None)]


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
