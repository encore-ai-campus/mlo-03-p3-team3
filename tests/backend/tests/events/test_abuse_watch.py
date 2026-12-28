"""도배와 반복 활동 찾기 (transforms/abuse_watch.py). Spark 없이 판단과 저장만 본다."""

import json
import re
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import create_engine, event, text

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "data-pipelines/transforms"))
import abuse_watch as abuse  # noqa: E402

NOON = datetime(2026, 12, 28, 12)
COMMENTS = abuse.Policy(7, "N01", 60, 30, "high", NOON - timedelta(days=1))


def did(seconds: int, total: int = 1, user: int = 1, rule: str = "N01", text_: int | None = None):
    at = NOON + timedelta(seconds=seconds)
    slot = int(at.replace(tzinfo=UTC).timestamp()) // abuse.STEP
    return {
        "rule": rule,
        "user_id": user,
        "slot": slot,
        "text": text_,
        "total": total,
        "first_at": at,
    }


def judged(rows, *policies):
    watch = abuse.Watch()
    return watch.judge(list(policies or (COMMENTS,)), watch.add(rows))


def test_the_threshold_itself_is_enough():
    assert judged([did(0, 29)]) == []
    (hit,) = judged([did(0, 30)])
    assert (hit["value"], hit["user"], hit["policy"]) == (30, 1, 7)
    assert json.loads(hit["evidence"])["reason"] == "count"


def test_a_burst_over_the_minute_boundary_is_found():
    """12:00:50부터 20초 동안 30번. 정각 1분으로 나눠 세면 놓친다."""
    (hit,) = judged([did(50, 15), did(65, 15)])
    assert hit["value"] == 30 and hit["first"] == NOON + timedelta(seconds=50)


def test_acts_farther_apart_than_the_window_do_not_add_up():
    assert judged([did(0, 15), did(60, 15)]) == []
    assert judged([did(0, 15), did(59, 15)])[0]["value"] == 30


def test_people_and_rules_are_counted_apart():
    assert judged([did(0, 20), did(0, 20, user=2), did(0, 20, rule="N02")]) == []


def test_the_same_text_is_found_earlier():
    assert judged([did(0, 9, text_=5), did(5, 9, text_=6)]) == []
    (hit,) = judged([did(0, 5, text_=5), did(20, 5, text_=5), did(20, 2, text_=6)])
    assert (hit["value"], hit["threshold"]) == (10, 10)
    assert json.loads(hit["evidence"])["reason"] == "same_text"
    few = COMMENTS._replace(threshold=2, rule="N02")
    # 기준이 작아도 두 번 되풀이한 것만으로는 잡지 않는다. 여기서는 횟수 기준에 걸린다.
    (hit,) = judged([did(0, 2, rule="N02", text_=1)], few)
    assert json.loads(hit["evidence"])["reason"] == "count"


def test_acts_before_the_policy_are_left_alone():
    assert judged([did(0, 40)], COMMENTS._replace(since=NOON + timedelta(minutes=1))) == []


def test_later_batches_add_to_the_same_incident():
    watch = abuse.Watch()
    assert watch.judge([COMMENTS], watch.add([did(0, 20)])) == []
    first = watch.judge([COMMENTS], watch.add([did(5, 12)]))
    watch.saved(first)
    assert watch.judge([COMMENTS], watch.add([did(70)])) == []
    more = watch.judge([COMMENTS], watch.add([did(20, 8)]))
    assert [hit["value"] for hit in first + more] == [32, 40]
    assert first[0]["key"] == more[0]["key"] == "7:user:1:2026-12-28:720"


def test_a_late_record_completes_an_earlier_window():
    watch = abuse.Watch()
    watch.judge([COMMENTS], watch.add([did(30, 20)]))
    (hit,) = watch.judge([COMMENTS], watch.add([did(0, 10)]))
    assert hit["value"] == 30


def test_old_acts_are_forgotten():
    watch = abuse.Watch()
    watch.saved(watch.judge([COMMENTS], watch.add([did(0, 40), did(3000, 1, user=2)])))
    watch.forget(NOON + timedelta(seconds=3700), timedelta(hours=1))
    assert list(watch.slots) == [("N01", 2)] and watch.sent == {}


def test_a_restart_reads_what_was_missed_and_the_window_before_it():
    held = timedelta(hours=1)
    off = NOON - timedelta(hours=5)
    assert abuse.read_from(off, held, NOON) == off - held
    assert abuse.read_from(None, held, NOON) == NOON - held
    assert abuse.read_from(NOON - timedelta(days=30), held, NOON) == NOON - abuse.IN_KAFKA


def test_the_name_is_the_same_as_the_manual_scan():
    """관리자 화면에서 직접 실행한 탐지와 같은 때의 사건은 하나여야 한다."""
    scan = (ROOT / "services/admin/backend/tmi_admin/modules/admin/detection/service.py").read_text(
        encoding="utf-8"
    )
    assert 'key = f"{p.id}:{target}:{ident}:{bucket}"' in scan
    assert 'f"{now.date()}:{bucket // p.window_seconds}"' in scan
    assert abuse.key_of(COMMENTS, 3, NOON) == "7:user:3:2026-12-28:720"


def test_every_event_and_its_person_are_in_the_contracts():
    for _, kinds, who in abuse.RULES:
        for kind in kinds:
            (path,) = (ROOT / "contracts/events").glob(f"{kind}.v*.json")
            assert f'"{who}"' in path.read_text(encoding="utf-8"), kind


@pytest.fixture
def db(tmp_path):
    install = (ROOT / "database/schema/install.sql").read_text(encoding="utf-8")
    engine = create_engine("sqlite://")

    @event.listens_for(engine, "connect")
    def attach(connection, _record):
        connection.execute(f"ATTACH DATABASE '{(tmp_path / 'admin').as_posix()}.db' AS tmi_admin")

    with engine.begin() as connection:
        for table in ("moderation_incidents", "detection_policies"):
            body = install[install.index(f"CREATE TABLE `{table}`") :]
            names = re.findall(r"^    `(\w+)`", body[: body.index("PRIMARY KEY")], re.M)
            connection.execute(
                text(
                    f"CREATE TABLE tmi_admin.{table} "
                    f"(id INTEGER PRIMARY KEY, {', '.join(names[1:])})"
                )
            )
    yield engine
    engine.dispose()


def test_an_incident_is_made_once_and_only_its_count_goes_up(db):
    (hit,) = judged([did(0, 30)])
    assert abuse.save(db, [hit], NOON) == 1
    with db.begin() as connection:
        connection.execute(text("UPDATE tmi_admin.moderation_incidents SET status = 'dismissed'"))
    assert abuse.save(db, [hit | {"value": 45}], NOON) == 0
    assert abuse.save(db, [hit | {"value": 31}], NOON) == 0
    with db.connect() as connection:
        (row,) = connection.execute(text("SELECT * FROM tmi_admin.moderation_incidents")).mappings()
    assert (row["hit_count"], row["observed_value"], row["status"]) == (45, 45, "dismissed")
    assert (row["source"], row["target_type"], row["target_id"]) == ("anomaly_rule", "user", 1)


def test_only_active_policies_about_people_are_read(db):
    rows = [
        (1, "N01", 1, "user"),
        (2, "N01", 0, "user"),
        (3, "M02", 1, "post"),
        (4, "N03", 1, "user"),
    ]
    with db.begin() as connection:
        for number, rule, active, target in rows:
            connection.execute(
                text(
                    "INSERT INTO tmi_admin.detection_policies (id, rule_code, is_active, target, "
                    "window_seconds, threshold, severity, created_at) "
                    "VALUES (:id, :rule, :active, :target, 600, 5, 'low', '2026-12-28 00:00:00')"
                ),
                {"id": number, "rule": rule, "active": active, "target": target},
            )
    policies = abuse.load_policies(db)
    assert [(policy.id, policy.rule) for policy in policies] == [(1, "N01"), (4, "N03")]
    assert abuse.longest(policies) == timedelta(minutes=10)
    assert abuse.longest([]) == timedelta(0)
