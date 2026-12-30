"""반복 활동 탐지 정책과 Spark 입력, 사건 저장을 확인한다."""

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
        (5, "N04", 0, "user"),
        (6, "N04", 1, "user"),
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
    assert [(policy.id, policy.rule) for policy in policies] == [(1, "N01"), (4, "N03"), (6, "N04")]
    assert abuse.longest(policies) == timedelta(minutes=10)
    assert abuse.longest([]) == timedelta(0)


SEARCH = abuse.Policy(10, "N04", 60, 3, "medium", NOON + timedelta(seconds=2))


def test_search_threshold_sample_and_window():
    sample = SEARCH._replace(threshold=30)
    assert judged([did(10, 29, rule="N04")], sample) == []
    burst = [did(10, 15, rule="N04"), did(60, 15, rule="N04")]
    assert judged(burst, sample._replace(window=30)) == []
    assert judged(burst, sample)[0]["value"] == 30
    assert not judged(burst, sample._replace(threshold=31))


def test_search_policy_changes_do_not_count_disabled_or_earlier_traffic(db):
    watch = abuse.Watch()

    def row(seconds, identities, policy=SEARCH):
        return did(seconds, len(identities), rule="N04") | {
            "searches": identities,
            "policy_id": policy.id,
        }

    first = [row(3, [1, 2]), row(10, [3])]
    hits = watch.judge([SEARCH], watch.add(first))
    assert [hit["value"] for hit in hits] == [3]
    assert json.loads(hits[0]["evidence"]) == {
        "window_seconds": 60,
        "reason": "count",
        "same_text": 0,
    }
    assert abuse.save(db, hits, NOON) == 1
    watch.saved(hits)
    # 같은 시간의 입력을 재처리해도 사건과 관측값 모두 증가하지 않는다.
    assert not watch.judge([SEARCH], watch.add(first))
    assert abuse.save(db, judged(first, SEARCH), NOON) == 0
    changed = SEARCH._replace(id=11, since=NOON + timedelta(seconds=11), threshold=2, window=20)
    assert not watch.judge([changed], watch.add([row(12, [4], changed)]))
    assert not watch.judge([changed], watch.add([row(32, [5], changed)]))
    (hit,) = watch.judge([changed], watch.add([row(33, [6], changed)]))
    assert (hit["policy"], hit["value"], hit["threshold"]) == (11, 2, 2)
    with db.begin() as connection:
        (stored,) = connection.execute(
            text("SELECT hit_count FROM tmi_admin.moderation_incidents")
        ).scalars()
        assert stored == 3


def test_completed_searches_are_distinct_and_failures_are_not_account_incidents(tmp_path):
    pytest.importorskip("pyspark")
    from ad_mart import session

    spark = session("search-abuse-local")
    source = tmp_path / "input"
    source.mkdir()

    def event(
        key,
        second=3,
        user=1,
        kind="search.completed",
        session=None,
        search_id=None,
        topic="tmi.activity.recorded.v1",
        **payload,
    ):
        at = (NOON + timedelta(seconds=second)).isoformat() + "Z"
        message = dict(
            event_id=f"e{key}",
            event_type=kind,
            occurred_at=at,
            schema_version=1,
            session_id=session,
            payload=dict(
                user_id=user,
                search_id=search_id or f"s{key}",
                result_count=0,
                scope="all",
                content="미노출",
                **payload,
            ),
        )
        return json.dumps({"timestamp": at, "topic": topic, "value": json.dumps(message)})

    records = [
        event(1, 1),
        event(2),
        event(2),
        event(3),
        event(4, 12),
        event(5, user=2),
        event(6, kind="search.refined"),
        event(7, kind="search.served"),
        event(8, kind="search.autocomplete"),
        event(9, kind="search.result_clicked"),
        event(10, user=None),
        event(11, user=9_000_000_000),
        event(12, session="feed0257-example"),
        event(13, topic="tmi.ops.recorded.v1"),
        event(14, kind="comment.created", author_id=5),
        event(15, kind="post.created", author_id=5),
        event(16, kind="like.added"),
        event(17, kind="follow.created", follower_id=1),
        event(18, kind="report.created", reporter_id=5),
        *[event(100 + i, user=i, kind="search.failed") for i in range(1, 21)],
    ]
    records.append(event(99, second=13, search_id="s2"))
    (source / "records.json").write_text("\n".join(records), encoding="utf-8")
    batches = []

    def check(batch, _):
        batches.extend(abuse.counted(batch, [SEARCH]))

    try:
        stream = spark.readStream.schema("timestamp TIMESTAMP,topic STRING,value STRING").json(
            str(source)
        )
        query = (
            abuse.acts(stream)
            .writeStream.foreachBatch(check)
            .option("checkpointLocation", str(tmp_path / "check"))
            .trigger(availableNow=True)
            .start()
        )
        query.awaitTermination()
    finally:
        spark.stop()
    hits = judged(batches, SEARCH)
    assert [(hit["user"], hit["value"]) for hit in hits] == [(1, 3)]
    assert all(row["text"] is None for row in batches if row["rule"] == "N04")
    assert "미노출" not in str(batches) and "s2" not in str(hits)
    assert {
        rule: sum(r["total"] for r in batches if r["rule"] == rule)
        for rule in ("N01", "N02", "N03", "N07")
    } == {"N01": 1, "N02": 1, "N03": 2, "N07": 1}
