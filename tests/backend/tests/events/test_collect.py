"""행동 이벤트 수집 API (#244, docs/design/behavior-events.md §5)."""

import json
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import event as sa_event
from sqlalchemy import select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from tests.contracts import FOLDER, problems
from tmi_sns.common import event_log
from tmi_sns.common.outbox import ACTIVITY_ENVELOPE
from tmi_sns.core.config import settings
from tmi_sns.modules.accounts.models import User
from tmi_sns.modules.ads import token
from tmi_sns.modules.events import contracts
from tmi_sns.modules.events import service as events_service
from tmi_sns.modules.events.models import EventOutbox
from tmi_sns.modules.events.router import BATCH_LIMIT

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
        assert problems(message) == []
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


def test_feed_request_id_is_sent_only_when_the_screen_has_one(client, sent):
    """옛 컨슈머는 모르는 필드를 격리하므로, 번호가 없으면 빈 값도 보내지 않는다."""
    request_id = str(uuid.uuid4())
    events = [exposed(feed_request_id=request_id), exposed(), exposed(feed_request_id=None)]
    response = client.post("/api/events", json=batch(*(one(event) for event in events)))

    assert response.json() == {"accepted": 3, "rejected": 0}
    assert [m["payload"].get("feed_request_id", "없음") for m, _ in sent] == [
        request_id,
        "없음",
        "없음",
    ]


def test_exposure_start_uses_the_corrected_clock(client, sent):
    """시작 시각도 사라진 시각과 같은 만큼 옮긴다. 말이 안 되는 값은 그 값만 버린다."""
    slow = NOW - timedelta(hours=9)
    end = slow - timedelta(seconds=5)
    starts = [end - timedelta(seconds=30), end + timedelta(seconds=1), end - timedelta(days=2)]
    events = [one(exposed(started_at=at.isoformat()), at=end) for at in starts]
    events.append(one(exposed(), at=end))
    response = client.post("/api/events", json=batch(*events, sent_at=slow.isoformat()))

    assert response.json() == {"accepted": 4, "rejected": 0}
    assert [m["payload"].get("started_at") for m, _ in sent] == [
        "2026-12-23T02:59:25.000Z",
        None,
        None,
        None,
    ]
    assert all("started_at" not in m["payload"] for m, _ in sent[1:])


def test_detail_view_tells_which_impression_it_came_from(client, sent):
    came = str(uuid.uuid4())
    views = [
        {"impression_id": str(uuid.uuid4()), "post_id": 7, "from_impression_id": came},
        {"impression_id": str(uuid.uuid4()), "post_id": 7},
    ]
    response = client.post("/api/events", json=batch(*(one(v, "post.viewed") for v in views)))

    assert response.json() == {"accepted": 2, "rejected": 0}
    assert sent[0][0]["payload"]["from_impression_id"] == came
    assert "from_impression_id" not in sent[1][0]["payload"]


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


def test_cdc_acceptance_waits_for_commit_and_preserves_browser_message(
    client, sent, engine, monkeypatch
):
    monkeypatch.setattr(settings, "activity_outbox_enabled", True)
    event = one(exposed())
    body = batch(event)
    for _ in range(2):
        response = client.post("/api/events", json=body)
        assert response.status_code == 202 and response.json() == {"accepted": 1, "rejected": 0}
    with Session(engine) as db:
        [row] = db.scalars(select(EventOutbox)).all()
        message = row.payload[ACTIVITY_ENVELOPE]
        assert message["event_id"] == row.event_id == event["event_id"]
        assert message["session_id"] == body["session_id"] and message["device"] == body["device"]
        assert message["payload"]["user_id"] is None and "event_seq" not in message
    assert sent == []


def test_cdc_db_failure_returns_503_for_retry(client, sent, monkeypatch):
    monkeypatch.setattr(settings, "activity_outbox_enabled", True)

    def unavailable(*_):
        raise OperationalError(None, None, Exception())

    monkeypatch.setattr(events_service, "accept_activity", unavailable)
    assert client.post("/api/events", json=batch(one(exposed()))).status_code == 503
    assert sent == []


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
    for path, text in contracts.files(FOLDER).items():
        assert path.read_text(encoding="utf-8") == text, (
            f"{path.name}이 코드와 다르다. python -m tmi_sns.modules.events.contracts를 실행한다."
        )


# ---- Kafka 전송 (라이브러리에 들어 있는 가짜 브로커로 확인) ----


@pytest.fixture
def broker(monkeypatch):
    sink = event_log.KafkaSink({"test.mock.num.brokers": 1})
    monkeypatch.setattr(settings, "kafka_bootstrap_servers", "mock")
    monkeypatch.setattr(event_log, "_sink", sink)
    yield sink
    sink.close()


@pytest.mark.any_event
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
    assert sink.lost == 3  # 검색 완료, 결과 한 쪽 반환, 글 노출


def test_queue_limit_refuses_instead_of_waiting(monkeypatch):
    sink = event_log.KafkaSink(
        {"bootstrap.servers": "127.0.0.1:1", "queue.buffering.max.messages": 5}
    )
    message = {"event_type": "post.viewed", "schema_version": 1, "payload": {}}
    assert [sink.send(message, 1) for _ in range(6)] == [True] * 5 + [False]
    sink._producer.purge()


# ---- 광고 (#254) ----


@pytest.fixture
def ad_token(monkeypatch):
    monkeypatch.setattr(settings, "impression_signing_key", "k" * 32)
    # sent가 고정한 시각과 같은 시계로 토큰을 만든다.
    monkeypatch.setattr(token.time, "time", NOW.timestamp)

    def make(user_id: int | None = None) -> str:
        return token.issue(31, 7, user_id, None)[0]

    return make


def ad_events(signed: str) -> list[dict]:
    timing = exposed()
    for name in ("impression_id", "post_id", "content_type"):
        del timing[name]
    return [
        one({"impression_token": signed, "visible_ms": 1000}, "ad.viewed"),
        one(timing | {"impression_token": signed}, "ad.exposed"),
        one({"impression_token": signed}, "ad.clicked"),
    ]


def member_id(engine) -> int:
    with Session(engine) as db:
        return db.scalars(select(User.id)).one()


def test_ad_events_get_ids_from_token(auth_client, engine, sent, ad_token):
    user_id = member_id(engine)
    response = auth_client.post("/api/events", json=batch(*ad_events(ad_token(user_id))))
    assert response.json() == {"accepted": 3, "rejected": 0}
    assert [m["event_type"] for m, _ in sent] == ["ad.viewed", "ad.exposed", "ad.clicked"]
    for message, key in sent:
        payload = message["payload"]
        assert "impression_token" not in payload
        assert (payload["creative_id"], payload["campaign_id"]) == (31, 7)
        assert (message["aggregate_type"], message["aggregate_id"]) == ("ad_creative", 31)
        assert key == payload["user_id"] == user_id
    assert len({m["payload"]["impression_id"] for m, _ in sent}) == 1
    assert set(sent[2][0]["payload"]) == {"impression_id", "creative_id", "campaign_id", "user_id"}


def test_forged_expired_or_others_token_is_rejected(
    auth_client, engine, sent, ad_token, monkeypatch
):
    user_id = member_id(engine)
    mine = ad_token(user_id)
    bad = [mine[:-1] + ("A" if mine[-1] != "A" else "B"), "x", ad_token(user_id + 1), ad_token()]
    for signed in bad:
        response = auth_client.post("/api/events", json=batch(*ad_events(signed)))
        assert response.json() == {"accepted": 0, "rejected": 3}
    # 다시 보내는 동안 만료된 것은 받고, 그보다 오래되면 거절한다.
    for late, accepted in ((60, 3), (121, 0)):
        at = NOW.timestamp() + token.TTL_SECONDS + late
        monkeypatch.setattr(token.time, "time", lambda at=at: at)
        response = auth_client.post("/api/events", json=batch(*ad_events(mine)))
        assert response.json()["accepted"] == accepted


def test_ad_event_values_are_checked(client, sent, ad_token):
    signed = ad_token()
    bad = [
        one({"impression_token": signed, "visible_ms": 999}, "ad.viewed"),
        one({"impression_token": signed, "creative_id": 1}, "ad.clicked"),
        one({}, "ad.clicked"),
        one({"impression_token": signed}, "ad.served"),
    ]
    assert client.post("/api/events", json=batch(*bad)).json() == {"accepted": 0, "rejected": 4}


def test_ad_events_are_rejected_when_ads_are_off(client, sent, ad_token, monkeypatch):
    signed = ad_token()
    monkeypatch.setattr(settings, "impression_signing_key", "")
    response = client.post("/api/events", json=batch(*ad_events(signed)))
    assert response.json() == {"accepted": 0, "rejected": 3}
