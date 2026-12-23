"""보낸 이벤트와 저장된 이벤트를 비교해 유실, 중복, 도착까지 걸린 시간을 표로 보여 준다.

python check_events.py day.jsonl kafka --brokers localhost:9092 --topic tmi.sim.activity.v1
MONGO_URL=mongodb://localhost:27017 python check_events.py day.jsonl mongo --db tmi

채팅이면 Kafka에서는 대화방별 순서도 보고, MongoDB에서는 메시지마다 마지막 상태가 맞는지 본다.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import uuid
from collections import Counter, defaultdict
from collections.abc import Iterable
from pathlib import Path

from make_events import FAKE_ID, SESSION_PREFIX
from send_events import addresses, check_topic, connection, is_chat, sent_log

COLUMNS = ("종류", "보냄", "저장", "유실", "유실률", "중복", "중복률", "p50", "p95", "최대")


def read_sent(path: Path) -> dict[str, tuple[str, int]]:
    rows = (line.rstrip("\n").split(",") for line in sent_log(path).open(encoding="utf-8"))
    return {event_id: (kind, int(at)) for event_id, kind, at in rows}


def compare(
    sent: dict[str, tuple[str, int]], received: Iterable[tuple[str, int | None, bool]]
) -> tuple[list[tuple], int]:
    """received는 (event_id, 도착 시각(ms) 또는 None, 가상 데이터인지). 표와 보낸 적 없는 가상 이벤트 수를 준다."""
    count: Counter[str] = Counter()
    delays: dict[str, list[int]] = defaultdict(list)
    strange = 0
    for event_id, at, simulated in received:
        if event_id not in sent:
            strange += simulated
            continue
        count[event_id] += 1
        kind, started = sent[event_id]
        if count[event_id] == 1 and at is not None:
            delays[kind].append(at - started)
    kinds: dict[str, list[str]] = defaultdict(list)
    for event_id, (kind, _) in sent.items():
        kinds[kind].append(event_id)

    def row(name: str, ids: list[str], waits: list[int]) -> tuple:
        stored = sum(event_id in count for event_id in ids)
        extra = sum(count[event_id] - 1 for event_id in ids if event_id in count)
        waits = sorted(waits)
        times = [
            f"{waits[int((len(waits) - 1) * q)]:,}ms" if waits else "-" for q in (0.5, 0.95, 1)
        ]
        lost = len(ids) - stored
        return (
            name, len(ids), stored, lost, f"{lost / len(ids):.3%}", extra, f"{extra / len(ids):.3%}",
            *times,
        )  # fmt: skip

    table = [row(kind, ids, delays[kind]) for kind, ids in sorted(kinds.items())]
    if sent:
        table.append(row("전체", list(sent), [w for waits in delays.values() for w in waits]))
    return table, strange


def is_simulated(event: dict) -> bool:
    if is_chat(event.get("event_type", "")):
        return event["payload"]["room_id"] > FAKE_ID
    return str(event.get("session_id", "")).startswith(SESSION_PREFIX)


class RoomOrder:
    """대화방마다 event_seq가 커지는 순서로 오는지 센다. 다시 온 이벤트는 중복으로 세므로 뺀다."""

    def __init__(self) -> None:
        self.wrong = 0
        self._last: dict[int, int] = {}
        self._seen: set[str] = set()

    def look(self, event: dict) -> None:
        if not is_chat(event["event_type"]) or event["event_id"] in self._seen:
            return
        self._seen.add(event["event_id"])
        room_id, number = event["payload"]["room_id"], event["event_seq"]
        self.wrong += number < self._last.get(room_id, 0)
        self._last[room_id] = max(number, self._last.get(room_id, 0))


def from_kafka(brokers: str, topic: str, group: str | None = None, look=None):
    """토픽을 처음부터 지금 끝까지 읽는다. 읽은 위치는 저장하지 않는다."""
    from confluent_kafka import (
        OFFSET_BEGINNING,
        TIMESTAMP_LOG_APPEND_TIME,
        Consumer,
        KafkaException,
        TopicPartition,
    )

    check_topic(topic, brokers)
    consumer = Consumer(
        connection(brokers)
        | {
            "group.id": group or f"tmi-sim-check-{uuid.uuid4()}",
            "enable.auto.commit": False,
        }
    )
    try:
        metadata = consumer.list_topics(topic, timeout=10)
        check_topic(topic, addresses(metadata))
        found = metadata.topics[topic]
        if found.error:
            raise KafkaException(found.error)
        left = {}
        for number in found.partitions:
            low, high = consumer.get_watermark_offsets(TopicPartition(topic, number), timeout=10)
            if high > low:
                left[number] = high
        consumer.assign([TopicPartition(topic, n, OFFSET_BEGINNING) for n in left])
        while left:
            messages = consumer.consume(5000, timeout=10)
            if not messages:
                raise SystemExit("Kafka에서 끝까지 읽지 못했습니다.")
            for message in messages:
                if message.error():
                    raise KafkaException(message.error())
                if message.offset() + 1 >= left.get(message.partition(), sys.maxsize):
                    del left[message.partition()]
                event = json.loads(message.value())
                if look:
                    look(event)
                kind, at = message.timestamp()
                # 보낸 쪽이 적은 시각이면 도착 시각이 아니므로 쓰지 않는다.
                arrived = at if kind == TIMESTAMP_LOG_APPEND_TIME else None
                yield event["event_id"], arrived, is_simulated(event)
    finally:
        consumer.close()


def from_mongo(collection):
    """컨슈머가 저장한 시각을 stored_at(UTC)에 남기면 걸린 시간도 잰다."""
    for document in collection.find({}, {"stored_at": 1, "session_id": 1}):
        stored = document.get("stored_at")
        at = int(stored.timestamp() * 1000) if stored else None
        yield str(document["_id"]), at, is_simulated(document)


def plain(value):
    """컨슈머는 번호를 BSON Decimal128로 저장한다. 그대로는 정수와 같다고 나오지 않는다."""
    return int(value.to_decimal()) if hasattr(value, "to_decimal") else value


CHAT_FIELDS = (
    "room_id",
    "seq",
    "sender_id",
    "message_type",
    "body",
    "ref_id",
    "reply_to_id",
)


def compare_chat(
    events: Iterable[dict], sent: dict[str, tuple[str, int]], documents: Iterable[dict]
) -> dict[str, int | str]:
    """보낸 이벤트로 메시지마다 마지막 상태를 정하고, chat_messages(명세 §9)와 비교한다."""
    final: dict[int, dict] = {}
    for event in events:
        old = final.get(event["aggregate_id"])
        if event["event_id"] in sent and (old is None or event["event_seq"] > old["event_seq"]):
            final[event["aggregate_id"]] = event
    count: Counter[str] = Counter()
    waits: list[int] = []
    for stored_document in documents:
        document = {name: plain(value) for name, value in stored_document.items()}
        event = final.get(document["_id"])
        if event is None:
            count["보낸 적 없음"] += 1
            continue
        count["저장"] += 1
        if document.get("event_seq") != event["event_seq"]:
            count["옛 상태"] += 1
        elif any(document.get(name) != event["payload"][name] for name in CHAT_FIELDS):
            count["내용 다름"] += 1
        elif stored := document.get("stored_at"):
            waits.append(int(stored.timestamp() * 1000) - sent[event["event_id"]][1])
        if event["event_type"] == "message.deleted" and document.get("body"):
            count["취소했는데 본문 남음"] += 1
    waits.sort()
    names = ("저장", "옛 상태", "내용 다름", "취소했는데 본문 남음", "보낸 적 없음")
    return (
        {"메시지": len(final), "빠짐": len(final) - count["저장"]}
        | {name: count[name] for name in names}
        | {
            name: f"{waits[int((len(waits) - 1) * q)]:,}ms" if waits else "-"
            for name, q in (("p50", 0.5), ("p95", 0.95), ("최대", 1))
        }
    )


def check_chat(path: Path, sent: dict[str, tuple[str, int]], collection) -> None:
    with path.open(encoding="utf-8") as f:
        documents = collection.find({"room_id": {"$gt": FAKE_ID}})
        result = compare_chat(map(json.loads, f), sent, documents)
    for name, value in result.items():
        print(f"{name}: {value:,}" if isinstance(value, int) else f"{name}: {value}")


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="보낸 이벤트와 저장된 이벤트 비교")
    ap.add_argument("file", type=Path)
    where = ap.add_subparsers(dest="where", required=True)
    kafka = where.add_parser("kafka")
    kafka.add_argument("--brokers", required=True)
    kafka.add_argument("--topic", default="tmi.sim.activity.v1")
    kafka.add_argument("--group", help="읽기 권한이 있는 그룹. 읽은 위치는 바꾸지 않는다")
    mongo = where.add_parser("mongo", help="접속 주소는 환경 변수 MONGO_URL로 준다")
    mongo.add_argument("--db", required=True)
    mongo.add_argument("--collection", help="기본값은 user_activities, 채팅은 chat_messages")
    args = ap.parse_args()

    sent = read_sent(args.file)
    chat = any(is_chat(kind) for kind, _ in sent.values())
    order = RoomOrder()
    if args.where == "kafka":
        received = from_kafka(args.brokers, args.topic, args.group, order.look)
    else:
        from pymongo import MongoClient

        client = MongoClient(os.environ["MONGO_URL"], tz_aware=True)
        name = args.collection or ("chat_messages" if chat else "user_activities")
        if chat:
            check_chat(args.file, sent, client[args.db][name])
            return 0
        received = from_mongo(client[args.db][name])
    table, strange = compare(sent, received)
    if not table:
        print("보낸 기록이 없습니다.")
        return 1
    print("| " + " | ".join(COLUMNS) + " |")
    print("|---|" + "---:|" * (len(COLUMNS) - 1))
    for row in table:
        print("| " + " | ".join(f"{v:,}" if isinstance(v, int) else v for v in row) + " |")
    if chat:
        print(f"\n대화방 안에서 순서가 뒤바뀐 이벤트: {order.wrong:,}건")
    if strange:
        print(
            f"\n보낸 기록에 없는 가상 이벤트가 {strange:,}건 있습니다. 이전 시험이 남은 것일 수 있습니다."
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
