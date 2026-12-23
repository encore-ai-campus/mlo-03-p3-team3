"""보낸 이벤트와 저장된 이벤트를 비교해 유실, 중복, 도착까지 걸린 시간을 표로 보여 준다.

python check_events.py day.jsonl kafka --brokers localhost:9092 --topic tmi.sim.activity.v1
MONGO_URL=mongodb://... python check_events.py day.jsonl mongo --db tmi_sim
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

from make_events import SESSION_PREFIX
from send_events import check_topic, sent_log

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
    return str(event.get("session_id", "")).startswith(SESSION_PREFIX)


def from_kafka(brokers: str, topic: str):
    """토픽을 처음부터 지금 끝까지 읽는다. 읽은 위치는 저장하지 않는다."""
    from confluent_kafka import (
        OFFSET_BEGINNING,
        TIMESTAMP_LOG_APPEND_TIME,
        Consumer,
        KafkaException,
        TopicPartition,
    )

    check_topic(topic)
    consumer = Consumer(
        {
            "bootstrap.servers": brokers,
            "group.id": f"tmi-sim-check-{uuid.uuid4()}",
            "enable.auto.commit": False,
        }
    )
    try:
        found = consumer.list_topics(topic, timeout=10).topics[topic]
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


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="보낸 이벤트와 저장된 이벤트 비교")
    ap.add_argument("file", type=Path)
    where = ap.add_subparsers(dest="where", required=True)
    kafka = where.add_parser("kafka")
    kafka.add_argument("--brokers", required=True)
    kafka.add_argument("--topic", default="tmi.sim.activity.v1")
    mongo = where.add_parser("mongo", help="접속 주소는 환경 변수 MONGO_URL로 준다")
    mongo.add_argument("--db", required=True)
    mongo.add_argument("--collection", default="user_activities")
    args = ap.parse_args()

    if args.where == "kafka":
        received = from_kafka(args.brokers, args.topic)
    else:
        from pymongo import MongoClient

        client = MongoClient(os.environ["MONGO_URL"], tz_aware=True)
        received = from_mongo(client[args.db][args.collection])
    table, strange = compare(read_sent(args.file), received)
    if not table:
        print("보낸 기록이 없습니다.")
        return 1
    print("| " + " | ".join(COLUMNS) + " |")
    print("|---|" + "---:|" * (len(COLUMNS) - 1))
    for row in table:
        print("| " + " | ".join(f"{v:,}" if isinstance(v, int) else v for v in row) + " |")
    if strange:
        print(
            f"\n보낸 기록에 없는 가상 이벤트가 {strange:,}건 있습니다. 이전 시험이 남은 것일 수 있습니다."
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
