"""행동 이벤트 수집 API (#244, docs/design/behavior-events.md §5)."""

import json
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import event as sa_event

from app.common import event_log
from app.core.config import settings
from app.modules.events import contracts
from app.modules.events import service as events_service
from app.modules.events.router import BATCH_LIMIT

NOW = datetime(2026, 12, 23, 3, 0, tzinfo=UTC)


def exposed(**changes) -> dict:
    return {
        "impression_id": str(uuid.uuid4()),
        "post_id": 101,
        "content_type": "image",
        "surface": "home_recommended",
        "position": 3,
        "nth": 1,
        "visible_ms": 5210,
        "max_continuous_ms": 4800,
        "primary_ms": 4900,
        "max_ratio": 0.95,
        "exit_reason": "scroll",
    } | changes


def watched(**changes) -> dict:
    return {
        "impression_id": str(uuid.uuid4()),
        "post_id": 101,
        "surface": "post_detail",
        "duration_ms": 31_000,
        "watched_ms": 18_200,
        "covered_ms": 17_000,
        "max_progress_pct": 55,
        "play_count": 1,
        "pause_count": 1,
        "seek_count": 0,
        "replay_count": 0,
        "autoplay": False,
        "completed": False,
    } | changes


def one(payload: dict, event_type: str = "post.exposed", at: datetime = NOW, **changes) -> dict:
    return {
        "event_id": str(uuid.uuid4()),
        "event_type": event_type,
        "occurred_at": at.isoformat(),
        "payload": payload,
    } | changes


def batch(*events: dict, **changes) -> dict:
    return {
        "session_id": str(uuid.uuid4()),
        "sent_at": NOW.isoformat(),
        "device": "mobile",
        "events": list(events),
    } | changes


@pytest.fixture
def sent(monkeypatch) -> list[tuple[dict, int | None]]:
    """Kafka로 나갈 이벤트를 모은다. 서버 시각은 NOW로 고정한다."""
    out: list[tuple[dict, int | None]] = []

    def publish(message, key=None):
        out.append((message, key))
        return True

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return NOW

    monkeypatch.setattr(events_service, "publish", publish)
    monkeypatch.setattr(events_service, "datetime", Clock)
    return out


def test_member_events_get_user_and_times_from_server(auth_client, sent):
    seen = one(exposed(), at=NOW - timedelta(seconds=14))
    video = one(watched(), "video.watched")
    opened = one({"impression_id": str(uuid.uuid4()), "post_id": 7}, "post.viewed")
    body = batch(seen, video, opened)
    response = auth_client.post("/api/events", json=body)
    assert response.status_code == 202, response.text
    assert response.json() == {"accepted": 3, "rejected": 0}

    message, key = sent[0]
    user_id = message["payload"]["user_id"]
    assert user_id is not None and key == user_id
    assert message == {
        "event_id": seen["event_id"],
        "event_type": "post.exposed",
        "schema_version": 1,
        "occurred_at": "2026-12-23T02:59:46.000Z",
        "received_at": "2026-12-23T03:00:00.000Z",
        "session_id": body["session_id"],
        "device": "mobile",
        "aggregate_type": "post",
        "aggregate_id": 101,
        "payload": seen["payload"] | {"user_id": user_id},
    }
    assert [m["event_type"] for m, _ in sent] == ["post.exposed", "video.watched", "post.viewed"]


def test_guest_events_have_no_user(client, sent):
    assert client.post("/api/events", json=batch(one(exposed()))).status_code == 202
    [(message, key)] = sent
    assert message["payload"]["user_id"] is None and key is None


def test_wrong_device_clock_is_corrected(client, sent):
    slow = NOW - timedelta(hours=9)
    body = batch(one(exposed(), at=slow - timedelta(seconds=5)), sent_at=slow.isoformat())
    assert client.post("/api/events", json=body).json()["accepted"] == 1
    assert sent[0][0]["occurred_at"] == "2026-12-23T02:59:55.000Z"


@pytest.mark.parametrize(
    "bad",
    [
        one(exposed(visible_ms=-1)),
        one(exposed(visible_ms=3_600_001, max_continuous_ms=0, primary_ms=0)),
        one(exposed(max_continuous_ms=6000)),
        one(exposed(primary_ms=6000)),
        one(exposed(max_ratio=1.2)),
        one(exposed(surface="admin")),
        one(exposed(post_id=0)),
        one(exposed(user_id=1)),
        one(exposed(title="글 내용")),
        one(watched(covered_ms=40_000), "video.watched"),
        one(watched(play_count=0), "video.watched"),
        one({"post_id": 1}, "like.added"),
        one({"post_id": 1}, "post.created"),
        one(exposed(), event_id="1"),
        one(exposed(), at=NOW + timedelta(minutes=1)),
        one(exposed(), at=NOW - timedelta(hours=25)),
        one(exposed(), occurred_at="2026-12-23T02:00:00"),
        {"event_type": "post.exposed"},
        {},
    ],
)
def test_bad_event_is_dropped_and_rest_is_kept(client, sent, bad):
    good = one(exposed())
    response = client.post("/api/events", json=batch(bad, good))
    assert (response.status_code, response.json()) == (202, {"accepted": 1, "rejected": 1})
    assert [m["event_id"] for m, _ in sent] == [good["event_id"]]


@pytest.mark.parametrize(
    "changes",
    [
        {"events": []},
        {"events": [one(exposed())] * 21},
        {"session_id": "x"},
        {"device": "ios"},
        {"sent_at": "어제"},
        {"user_id": 1},
    ],
)
def test_bad_batch_is_refused(client, sent, changes):
    assert client.post("/api/events", json=batch(one(exposed()), **changes)).status_code == 422
    assert sent == []


def test_batch_size_and_rate_limits(client, sent):
    huge = one(exposed(note="가" * 30_000))
    assert client.post("/api/events", json=batch(huge)).status_code == 413
    codes = [client.post("/api/events", json=batch(one(exposed()))).status_code for _ in range(31)]
    assert codes == [202] * BATCH_LIMIT + [429]


def test_full_queue_returns_503_so_client_resends(client, sent, monkeypatch):
    monkeypatch.setattr(events_service, "publish", lambda *args: False)
    response = client.post("/api/events", json=batch(one(exposed())))
    assert (response.status_code, response.json()["code"]) == (503, "SERVICE_UNAVAILABLE")


def test_events_do_not_add_queries(auth_client, sent, engine):
    counted: list[str] = []
    sa_event.listen(engine, "before_cursor_execute", lambda *args: counted.append(args[2]))
    auth_client.post("/api/events", json=batch(one(exposed())))
    single = len(counted)
    counted.clear()
    auth_client.post("/api/events", json=batch(*(one(exposed()) for _ in range(20))))
    assert len(counted) == single
    assert all(query.lstrip().upper().startswith("SELECT") for query in counted)


def test_contract_files_match_code():
    for path, text in contracts.files().items():
        assert path.read_text(encoding="utf-8") == text, (
            f"{path.name}이 코드와 다르다. python -m app.modules.events.contracts를 실행한다."
        )


# ---- Kafka 전송 (라이브러리에 들어 있는 가짜 브로커로 확인) ----


@pytest.fixture
def broker(monkeypatch):
    sink = event_log.KafkaSink({"test.mock.num.brokers": 1})
    monkeypatch.setattr(settings, "kafka_bootstrap_servers", "mock")
    monkeypatch.setattr(event_log, "_sink", sink)
    yield sink
    sink.close()


def test_kafka_keeps_order_per_member(broker, monkeypatch):
    delivered = []
    done = broker._delivered

    def delivered_to(error, message):
        done(error, message)
        delivered.append(message)

    broker._delivered = delivered_to
    for n in range(50):
        event_log.log_event("post.viewed", "post", n, {"user_id": 1 + n % 2, "post_id": n})
    broker.close()

    assert broker.lost == 0 and len(delivered) == 50
    for user in (b"1", b"2"):
        mine = [m for m in delivered if m.key() == user]
        assert len({m.partition() for m in mine}) == 1
        ordered = sorted(mine, key=lambda m: m.offset())
        posts = [json.loads(m.value())["payload"]["post_id"] for m in ordered]
        assert posts == sorted(posts) and len(posts) == 25
    assert {m.topic() for m in delivered} == {event_log.TOPIC}


def test_requests_work_while_kafka_is_down(auth_client, monkeypatch):
    sink = event_log.KafkaSink({"bootstrap.servers": "127.0.0.1:1", "message.timeout.ms": 100})
    monkeypatch.setattr(settings, "kafka_bootstrap_servers", "127.0.0.1:1")
    monkeypatch.setattr(event_log, "_sink", sink)
    assert auth_client.get("/api/search", params={"q": "고양이"}).status_code == 200
    body = batch(one(exposed(), at=datetime.now(UTC)), sent_at=datetime.now(UTC).isoformat())
    assert auth_client.post("/api/events", json=body).status_code == 202
    sink.close()
    assert sink.lost == 2


def test_queue_limit_refuses_instead_of_waiting(monkeypatch):
    sink = event_log.KafkaSink(
        {"bootstrap.servers": "127.0.0.1:1", "queue.buffering.max.messages": 5}
    )
    message = {"event_type": "post.viewed", "schema_version": 1, "payload": {}}
    assert [sink.send(message, 1) for _ in range(6)] == [True] * 5 + [False]
    sink._producer.purge()
