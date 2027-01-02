"""Outbox 발행기(data-pipelines/ingestion/kafka/publisher.py). Kafka는 메모리로 흉내 낸다."""

import importlib.util
import json
from datetime import timedelta
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from tmi_sns.common.outbox import write_activity, write_event
from tmi_sns.db.base import utcnow
from tmi_sns.modules.events.models import EventOutbox

ROOT = Path(__file__).resolve().parents[4]
spec = importlib.util.spec_from_file_location(
    "outbox_publisher", ROOT / "data-pipelines/ingestion/kafka/publisher.py"
)
publisher = importlib.util.module_from_spec(spec)
spec.loader.exec_module(publisher)

pytestmark = pytest.mark.any_event


class Failure:
    def __init__(self, name):
        self._name = name

    def name(self):
        return self._name


class FakeKafka:
    """down이면 아무것도 받지 않는다. reject에 넣은 토픽은 거절한다."""

    def __init__(self):
        self.received, self.queue, self.down, self.reject = [], [], False, {}

    def produce(self, on_delivery, **message):
        self.queue.append((message, on_delivery))

    def flush(self, _timeout):
        if self.down:
            return len(self.queue)
        for message, on_delivery in self.queue:
            reason = self.reject.get(message["topic"])
            if reason is None:
                self.received.append(message)
            on_delivery(Failure(reason) if reason else None, None)
        self.queue = []
        return 0


@pytest.fixture
def kafka():
    return FakeKafka()


def add(engine, event_type, payload, aggregate_id=1, version=1, aggregate_type="post"):
    with Session(engine) as db:
        event = write_event(db, event_type, aggregate_type, aggregate_id, payload, version)
        db.commit()
        return event.id


def send(engine, kafka, stopping=lambda: False):
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as db:
        return publisher.publish_batch(db, kafka, stopping)


def rows(engine):
    with Session(engine) as db:
        return list(db.scalars(select(EventOutbox).order_by(EventOutbox.id)))


@pytest.mark.parametrize(
    ("event_type", "payload", "topic", "key"),
    [
        ("post.updated", {"post_id": 7, "author_id": 3}, "tmi.posts.changed.v1", "7"),
        ("comment.created", {"comment_id": 1, "post_id": 7}, "tmi.comments.changed.v1", "7"),
        ("message.created", {"message_id": 1, "room_id": 9}, "tmi.chat.changed.v1", "9"),
        ("like.added", {"post_id": 7, "user_id": 3}, "tmi.activity.recorded.v1", "3"),
        ("bookmark.removed", {"post_id": 7, "user_id": 3}, "tmi.activity.recorded.v1", "3"),
        ("repost.added", {"post_id": 7, "user_id": 3}, "tmi.activity.recorded.v1", "3"),
        ("follow.created", {"follower_id": 4, "followee_id": 5}, "tmi.activity.recorded.v1", "4"),
        ("moderation.action_applied", {"action_id": 1}, "tmi.ops.recorded.v1", "1"),
    ],
)
def test_topic_and_key(engine, kafka, event_type, payload, topic, key):
    seq = add(engine, event_type, payload, version=2)
    assert send(engine, kafka) == (1, 0)

    [sent] = kafka.received
    event = json.loads(sent["value"])
    assert (sent["topic"], sent["key"]) == (topic, key)
    assert sent["headers"] == {"event_type": event_type, "schema_version": "2"}
    assert event["event_seq"] == seq and event["payload"] == payload
    assert event["occurred_at"].endswith("Z") and len(event["occurred_at"]) == 24
    assert rows(engine)[0].published_at is not None
    assert send(engine, kafka) == (0, 0)


def test_every_outbox_contract_has_a_topic():
    """새 업무 이벤트를 추가하면 보낼 토픽도 정하게 한다."""
    kinds = set()
    for path in (ROOT / "contracts/events").glob("*.json"):
        if "event_seq" in json.loads(path.read_text(encoding="utf-8"))["properties"]:
            kinds.add(path.name.split(".")[0])
    assert kinds == publisher.ROUTES.keys()


def test_old_content_events_are_skipped_but_others_are_sent(engine, kafka):
    add(engine, "post.created", {"post_id": 1})
    add(engine, "comment.deleted", {"comment_id": 1})
    add(engine, "like.added", {"post_id": 1, "user_id": 2})
    assert send(engine, kafka) == (3, 0)
    assert [m["topic"] for m in kafka.received] == ["tmi.activity.recorded.v1"]
    assert [r.last_error for r in rows(engine)] == [publisher.SKIPPED, publisher.SKIPPED, None]
    assert all(r.published_at for r in rows(engine))


def test_old_search_records_are_not_sent(engine, kafka):
    add(engine, "search.completed", {"keyword_id": 1})
    add(engine, "like.added", {"post_id": 1, "user_id": 2})
    assert send(engine, kafka) == (2, 0)
    assert [m["headers"]["event_type"] for m in kafka.received] == ["like.added"]
    search, _ = rows(engine)
    assert search.published_at is not None and search.last_error == publisher.SKIPPED_MOVED


def test_cdc_cutover_leaves_only_owned_rows_for_connector(engine, kafka, monkeypatch):
    old = add(engine, "like.added", {"post_id": 1, "user_id": 2})
    new = add(engine, "like.added", {"post_id": 1, "user_id": 2})
    add(engine, "comment.deleted", {"comment_id": 1})
    add(engine, "account.created", {"user_id": 2})
    monkeypatch.setattr(publisher.settings, "outbox_cdc_min_id", new)
    assert send(engine, kafka) == (3, 0)
    assert [m["headers"]["event_type"] for m in kafka.received] == ["like.added", "account.created"]
    assert json.loads(kafka.received[0]["value"])["event_seq"] == old
    assert [r.id for r in rows(engine) if r.published_at is None] == [new]
    monkeypatch.setattr(publisher.settings, "outbox_cdc_min_id", 0)
    assert send(engine, kafka) == (1, 0)
    assert json.loads(kafka.received[-1]["value"])["event_seq"] == new


def test_cdc_search_fallback_keeps_original_activity_envelope(engine, kafka, monkeypatch):
    message = json.loads(
        (ROOT / "contracts/events/examples/search.completed.v1.json").read_text(encoding="utf-8")
    )
    with Session(engine) as db:
        row = write_activity(db, message)
        db.commit()
        minimum = row.id
    monkeypatch.setattr(publisher.settings, "outbox_cdc_min_id", minimum)
    assert send(engine, kafka) == (0, 0)
    monkeypatch.setattr(publisher.settings, "outbox_cdc_min_id", 0)
    assert send(engine, kafka) == (1, 0)
    [record] = kafka.received
    assert json.loads(record["value"]) == message
    assert record["topic"] == "tmi.activity.recorded.v1"
    assert record["key"] == str(message["payload"]["user_id"])


def test_unconfirmed_events_are_sent_again_with_the_same_id(engine, kafka):
    add(engine, "message.created", {"room_id": 1, "body": "비밀"}, aggregate_type="message")
    kafka.down = True
    assert send(engine, kafka, stopping=lambda: True) == (0, 0)
    [row] = rows(engine)
    assert row.published_at is None

    again = FakeKafka()  # 다시 켠 발행기
    assert send(engine, again) == (1, 0)
    assert json.loads(again.received[0]["value"])["event_id"] == row.event_id


def test_rejected_events_stay_with_the_reason(engine, kafka, caplog):
    add(engine, "message.created", {"room_id": 1, "body": "비밀"}, aggregate_type="message")
    add(engine, "like.added", {"post_id": 1, "user_id": 2})
    kafka.reject = {"tmi.chat.changed.v1": "TOPIC_AUTHORIZATION_FAILED"}
    assert send(engine, kafka) == (1, 1)
    chat, like = rows(engine)
    assert (chat.published_at, chat.attempts) == (None, 1)
    assert chat.last_error == "TOPIC_AUTHORIZATION_FAILED"
    assert like.published_at is not None
    assert "비밀" not in caplog.text

    kafka.reject = {}
    assert send(engine, kafka) == (1, 0)
    assert rows(engine)[0].last_error is None


def test_sends_in_order_and_in_batches(engine, kafka, monkeypatch):
    monkeypatch.setattr(publisher, "BATCH", 2)
    ids = [add(engine, "like.added", {"post_id": 1, "user_id": 2}) for _ in range(5)]
    while send(engine, kafka) != (0, 0):
        pass
    assert [json.loads(m["value"])["event_seq"] for m in kafka.received] == ids


def test_clean_removes_only_published_rows_past_their_time(engine):
    now = utcnow()
    kept = {}
    for name, kind, days in [
        ("채팅 이틀", "message", 2),
        ("채팅 방금", "message", 0),
        ("글 이틀", "post", 2),
        ("글 여드레", "post", 8),
        ("미발행", "message", None),
    ]:
        row_id = add(engine, f"{kind}.updated", {}, aggregate_type=kind)
        kept[row_id] = name
        with Session(engine) as db:
            row = db.get(EventOutbox, row_id)
            row.occurred_at = now - timedelta(days=30)
            row.published_at = None if days is None else now - timedelta(days=days)
            db.commit()
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as db:
        assert publisher.clean(db, now) == 2
    assert [kept[r.id] for r in rows(engine)] == ["채팅 방금", "글 이틀", "미발행"]


def test_cdc_all_boundary_leaves_every_later_row_for_connector(engine, kafka, monkeypatch):
    first = add(engine, "like.added", {"post_id": 1, "user_id": 2})
    backlog = add(engine, "account.created", {"user_id": 2}, aggregate_type="user")
    every = add(engine, "post.updated", {"post_id": 7, "author_id": 3}, version=2)
    add(engine, "report.created", {"report_id": 1}, aggregate_type="report")
    monkeypatch.setattr(publisher.settings, "outbox_cdc_min_id", first)
    monkeypatch.setattr(publisher.settings, "outbox_cdc_all_min_id", every)
    # 첫 경계부터 지정 유형은 이미 Debezium이 보냈고, 그 밖의 잔량만 Python이 보낸다.
    assert send(engine, kafka) == (1, 0)
    [record] = kafka.received
    assert json.loads(record["value"])["event_seq"] == backlog
    assert record["topic"] == "tmi.ops.recorded.v1"
    assert [r.id for r in rows(engine) if r.published_at is None] == [first, every, every + 1]


def test_rollback_sends_stored_post_activity_instead_of_skipping_it(engine, kafka):
    message = json.loads(
        (ROOT / "contracts/events/examples/post.viewed.v1.json").read_text(encoding="utf-8")
    )
    with Session(engine) as db:
        write_activity(db, message)
        db.commit()
    assert send(engine, kafka) == (1, 0)
    [record] = kafka.received
    assert json.loads(record["value"]) == message
    assert record["topic"] == "tmi.activity.recorded.v1"


class Delivered:
    """Debezium이 Kafka에 이미 보낸 레코드. 확인 소비자는 헤더만 읽는다."""

    def __init__(self, row_id, event_id, offset):
        self._headers = [
            ("outbox_id", str(row_id).encode()),
            ("outbox_event_id", event_id.encode()),
        ]
        self._offset = offset

    def error(self):
        return None

    def headers(self):
        return self._headers

    def topic(self):
        return "tmi.posts.changed.v1"

    def partition(self):
        return 0

    def offset(self):
        return self._offset


class AckConsumer:
    def __init__(self, records):
        self.records, self.committed, self.waited = records, [], None

    def consume(self, num_messages, timeout):
        self.waited = timeout
        batch, self.records = self.records, []
        return batch

    def commit(self, offsets, asynchronous):
        self.committed += offsets
        return offsets


def test_cdc_rows_already_delivered_are_confirmed_not_resent(engine, kafka, monkeypatch):
    """운영 잔량(id >= 64144): Debezium이 보낸 유형은 다시 보내지 않고 헤더로 완료만 기록한다."""
    post = {"post_id": 7, "author_id": 3}
    minimum = add(engine, "comment.created", {"comment_id": 1, "post_id": 7}, version=2)
    delivered = [
        minimum,
        add(engine, "message.created", {"room_id": 1}, aggregate_type="message"),
        add(engine, "like.added", {"post_id": 7, "user_id": 2}),
        add(engine, "bookmark.added", {"post_id": 7, "user_id": 2}),
        add(engine, "follow.created", {"follower_id": 2, "followee_id": 3}, aggregate_type="user"),
    ]
    dropped = [
        add(engine, "post.created", post, version=2),
        add(engine, "post.updated", post, version=2),
        add(engine, "post.deleted", post, version=2),
        add(engine, "report.created", {"report_id": 1}, aggregate_type="report"),
        add(engine, "block.created", {"blocker_id": 2, "blocked_id": 3}, aggregate_type="user"),
    ]
    every = dropped[-1] + 1
    monkeypatch.setattr(publisher.settings, "outbox_cdc_min_id", minimum)
    monkeypatch.setattr(publisher.settings, "outbox_cdc_all_min_id", every)
    while send(engine, kafka) != (0, 0):
        pass
    sent = [json.loads(m["value"])["event_seq"] for m in kafka.received]
    assert sent == dropped
    by_id = {r.id: r for r in rows(engine)}
    assert all(by_id[i].published_at is None for i in delivered)

    consumer = AckConsumer(
        [Delivered(i, by_id[i].event_id, n) for n, i in enumerate(delivered)]
        + [Delivered(delivered[0], "00000000-0000-4000-8000-000000000000", 99)]  # 다른 UUID
    )
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as db:
        publisher.mark_cdc_delivered(db, consumer)
    assert all(r.published_at is not None for r in rows(engine))
    assert len(kafka.received) == len(dropped)  # 완료 기록은 다시 보내지 않는다.
    assert consumer.committed[0].offset == 100


@pytest.mark.parametrize("every, wait", [(0, 0.1), (10, 5)])
def test_cdc_ack_waits_long_only_when_debezium_sends_everything(monkeypatch, every, wait):
    """Python도 보내는 동안(되돌린 때 포함)에는 발행이 확인 때문에 늦어지지 않는다."""
    monkeypatch.setattr(publisher.settings, "outbox_cdc_all_min_id", every)
    consumer = AckConsumer([])
    publisher.mark_cdc_delivered(None, consumer)
    assert consumer.waited == wait
    assert consumer.committed == []
