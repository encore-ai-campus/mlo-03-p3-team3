"""가상 채팅 도구(simulation/events)의 형식, 규칙, 대조 결과 (#253)."""

import json
import sys
import time
from collections import Counter, defaultdict
from datetime import UTC, date, datetime
from pathlib import Path

import pytest

from tests.contracts import problems
from tests.events.test_read_mongo import Decimal128

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "simulation/events"))
import check_events  # noqa: E402
import make_chat  # noqa: E402
import send_events  # noqa: E402

DAY = date(2026, 12, 22)
TOPIC = "tmi.sim.chat.changed.v1"


@pytest.fixture(scope="module")
def chat() -> list[dict]:
    return make_chat.generate(3000, 60, DAY, 1)


@pytest.fixture
def sent(chat) -> dict:
    return {event["event_id"]: (event["event_type"], 1000) for event in chat}


def consumer(events, stored_at=None) -> dict[int, dict]:
    """명세 §9대로 번호가 더 클 때만 바꾸는 컨슈머가 남길 문서."""
    documents: dict[int, dict] = {}
    for event in events:
        old = documents.get(event["aggregate_id"])
        if old is None or old["event_seq"] < event["event_seq"]:
            documents[event["aggregate_id"]] = event["payload"] | {
                "_id": event["aggregate_id"],
                "event_seq": event["event_seq"],
                "stored_at": stored_at,
            }
    return documents


def as_stored(documents: dict[int, dict]) -> list[dict]:
    """컨슈머(ingestion/mongodb/chat.py)는 번호를 모두 Decimal128로 저장한다."""
    return [
        {name: Decimal128(v) if type(v) is int else v for name, v in document.items()}
        for document in documents.values()
    ]


def test_same_settings_make_same_events(chat):
    assert make_chat.generate(3000, 60, DAY, 1) == chat
    assert make_chat.generate(3000, 60, DAY, 2) != chat


def test_events_match_contracts(chat):
    assert {event["event_type"] for event in chat} == {
        "message.created",
        "message.updated",
        "message.deleted",
    }
    assert [found for event in chat for found in problems(event)] == []


def test_messages_follow_service_rules(chat):
    assert sum(event["event_type"] == "message.created" for event in chat) == 3000
    assert len({event["payload"]["room_id"] for event in chat}) == 60
    numbers = [event["event_seq"] for event in chat]
    assert numbers == sorted(set(numbers))
    times = [event["occurred_at"] for event in chat]
    assert times == sorted(times)

    rooms = defaultdict(list)
    now: dict[int, dict] = {}
    for event in chat:
        message, kind = event["payload"], event["event_type"]
        before = now.get(message["message_id"])
        assert event["aggregate_id"] == message["message_id"] > make_chat.FAKE_ID
        assert check_events.is_simulated(event)
        if kind == "message.created":
            assert before is None
            rooms[message["room_id"]].append(message)
            assert (message["message_type"] == "text") == bool(message["body"])
            assert (message["message_type"] == "text") == (message["ref_id"] is None)
            if message["reply_to_id"]:
                original = now[message["reply_to_id"]]
                assert original["room_id"] == message["room_id"]
                assert original["message_type"] != "deleted"
        elif kind == "message.updated":
            assert before["message_type"] == message["message_type"] == "text"
        else:
            assert before["message_type"] != "deleted"
            assert (message["message_type"], message["body"], message["ref_id"]) == (
                "deleted",
                None,
                None,
            )
        now[message["message_id"]] = message
    for messages in rooms.values():
        assert [m["seq"] for m in messages] == list(range(1, len(messages) + 1))
        assert len({m["sender_id"] for m in messages}) <= make_chat.MAX_MEMBERS


def test_other_days_use_other_numbers(chat):
    tomorrow = make_chat.generate(3000, 60, date(2026, 12, 23), 1)
    for name in ("room_id", "message_id"):
        today = {event["payload"][name] for event in chat}
        assert today.isdisjoint(event["payload"][name] for event in tomorrow)


def test_kafka_round_trip_keeps_room_order(tmp_path, chat, monkeypatch):
    """라이브러리의 가짜 브로커로 보내고 다시 읽는다. 키가 대화방이라 방마다 순서가 같다."""
    from confluent_kafka import Producer

    monkeypatch.delenv("KAFKA_SECURITY_PROTOCOL", raising=False)
    monkeypatch.delenv("KAFKA_USERNAME", raising=False)
    producer = Producer({"test.mock.num.brokers": 1, "partitioner": "murmur2_random"})
    brokers = ",".join(f"{b.host}:{b.port}" for b in producer.list_topics().brokers.values())
    sent = {}
    result = send_events.to_kafka(
        (json.dumps(event) for event in chat),
        producer,
        TOPIC,
        lambda event_id, kind, at: sent.update({event_id: (kind, at)}),
    )
    assert result["보냄"] == len(chat) == len(sent)
    order = check_events.RoomOrder()
    received = check_events.from_kafka(brokers, TOPIC, "tmi-sim-chat", order.look)
    table, strange = check_events.compare(sent, received)
    assert strange == order.wrong == 0
    assert table[-1][:7] == ("전체", len(chat), len(chat), 0, "0.000%", 0, "0.000%")


def test_rate_does_not_inflate_delay(chat):
    """속도를 늦춰 쉬는 동안에도 확인 응답을 읽는다."""
    from confluent_kafka import Producer

    producer = Producer({"test.mock.num.brokers": 1})
    source = (json.dumps(event) for event in chat[:100])
    began = time.perf_counter()
    result = send_events.to_kafka(source, producer, TOPIC, lambda *row: None, rate=100)
    assert time.perf_counter() - began >= 0.9
    assert result["보냄"] == 100
    assert result["p95 ms"] < 200  # 1초 가까이 쉬지만 그 시간이 들어가지 않는다


def test_room_order_counts_late_events(chat):
    first, second, third = [
        e for e in chat if e["payload"]["room_id"] == chat[0]["payload"]["room_id"]
    ][:3]
    order = check_events.RoomOrder()
    for event in (first, third, third, second, first):  # 다시 온 third와 first는 중복이다
        order.look(event)
    assert order.wrong == 1


def test_mongo_holds_the_last_state(chat, sent):
    stored = datetime.fromtimestamp(3, UTC)
    documents = consumer(reversed(chat), stored)  # 거꾸로 와도 마지막 상태는 같다
    assert check_events.compare_chat(chat, sent, as_stored(documents)) == {
        "메시지": 3000,
        "빠짐": 0,
        "저장": 3000,
        "옛 상태": 0,
        "내용 다름": 0,
        "취소했는데 본문 남음": 0,
        "보낸 적 없음": 0,
        "p50": "2,000ms",
        "p95": "2,000ms",
        "최대": "2,000ms",
    }


def test_mongo_problems_are_found(chat, sent):
    documents = consumer(chat)
    last = {event["aggregate_id"]: event for event in chat}
    kinds = Counter(event["event_type"] for event in last.values())
    assert kinds["message.deleted"] and kinds["message.updated"]
    unsent = next(e for e in last.values() if e["event_type"] == "message.deleted")
    created = [e["aggregate_id"] for e in last.values() if e["event_type"] == "message.created"]
    old = next(
        e for e in chat if e["aggregate_id"] == unsent["aggregate_id"] and e["payload"]["body"]
    )
    documents[unsent["aggregate_id"]] |= old["payload"] | {"event_seq": old["event_seq"]}
    documents[created[0]]["seq"] += 1
    del documents[created[1]]
    documents[1] = {"_id": 1}
    found = check_events.compare_chat(chat, sent, as_stored(documents))
    assert {name: found[name] for name in found if found[name] and name[0] != "p"} == {
        "메시지": 3000,
        "빠짐": 1,
        "저장": 2999,
        "옛 상태": 1,
        "내용 다름": 1,
        "취소했는데 본문 남음": 1,
        "보낸 적 없음": 1,
        "최대": "-",
    }


def test_unconfirmed_events_are_not_expected(chat, sent):
    """전송이 확인되지 않은 이벤트는 저장되지 않았어도 빠진 것으로 세지 않는다."""
    del sent[chat[-1]["event_id"]]
    documents = consumer(chat[:-1])
    found = check_events.compare_chat(chat, sent, as_stored(documents))
    assert found["빠짐"] == found["옛 상태"] == found["내용 다름"] == 0
