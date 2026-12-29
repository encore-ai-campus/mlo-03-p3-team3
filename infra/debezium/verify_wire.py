"""Debezium이 보낸 레코드가 Python 발행기와 같은 바이트인지 운영에서 표본으로 확인한다(읽기 전용).

  python infra/debezium/verify_wire.py --since-id <B> [--per-type 3] [--timeout 120]

Outbox에서 `id >= B`인 행을 유형·버전마다 몇 건 고르고, 다섯 토픽에서 `outbox_id` 헤더가 같은
레코드를 찾아 Python 발행기 message()와 토픽·키·헤더·값 바이트를 비교한다. DB는 SELECT만 하고,
Kafka는 그룹 없이 assign으로 읽어 소비 위치를 남기지 않는다. 이벤트 본문은 출력하지 않는다.
환경 변수는 발행기와 같다(DATABASE_URL, KAFKA_*).
"""

import argparse
import importlib.util
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TOPICS = (
    "tmi.posts.changed.v1",
    "tmi.comments.changed.v1",
    "tmi.chat.changed.v1",
    "tmi.activity.recorded.v1",
    "tmi.ops.recorded.v1",
)


def load_publisher():
    sys.path.insert(0, str(ROOT / "services/sns/backend"))
    spec = importlib.util.spec_from_file_location(
        "outbox_publisher", ROOT / "data-pipelines/ingestion/kafka/publisher.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def sample(db, publisher, since_id: int, per_type: int) -> dict[int, dict]:
    """유형·버전마다 가장 앞의 행. 보내지 않는 행(버전 1 글·댓글 등)은 기대값 None"""
    from sqlalchemy import func, select

    table = publisher.EventOutbox.__table__
    ranked = select(
        table,
        func.row_number()
        .over(partition_by=(table.c.event_type, table.c.schema_version), order_by=table.c.id)
        .label("n"),
    ).where(table.c.id >= since_id)
    ranked = ranked.subquery()
    ids = list(db.scalars(select(ranked.c.id).where(ranked.c.n <= per_type)))
    picked = {}
    for row in db.execute(select(table).where(table.c.id.in_(ids)).order_by(table.c.id)):
        picked[row.id] = {
            "label": f"{row.event_type} v{row.schema_version}",
            "occurred_at": row.occurred_at,
            "expected": None if publisher.skipped(row) else publisher.message(row),
        }
    return picked


def fetch(config: dict, picked: dict[int, dict], timeout: float) -> dict[int, object]:
    """행보다 1분 앞의 위치부터 다섯 토픽을 읽어 같은 행의 레코드를 모은다.

    Debezium 레코드는 outbox_id 헤더로, Python 발행기 레코드는 값의 event_seq로 찾는다.
    """
    from confluent_kafka import Consumer, TopicPartition

    start = min(item["occurred_at"] for item in picked.values())
    since_ms = int(start.timestamp() * 1000) - 60_000
    consumer = Consumer(
        config | {"group.id": "tmi-verify-wire", "enable.auto.commit": False, "log_level": 0}
    )
    try:
        partitions = []
        for topic in TOPICS:
            meta = consumer.list_topics(topic, timeout=10).topics[topic]
            partitions += [TopicPartition(topic, p, since_ms) for p in meta.partitions]
        consumer.assign(consumer.offsets_for_times(partitions, timeout=10))
        wanted = {str(row_id).encode() for row_id in picked}
        found = {}
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline and len(found) < len(picked):
            for record in consumer.consume(500, 1.0):
                if record.error():
                    continue
                headers = dict(record.headers() or ())
                if headers.get("outbox_id") in wanted:
                    found.setdefault(int(headers["outbox_id"]), record)
                elif "outbox_id" not in headers and b'"event_seq":' in (record.value() or b""):
                    # Python 발행기는 outbox_id 헤더를 붙이지 않는다. event_seq가 Outbox id다.
                    seq = json.loads(record.value()).get("event_seq")
                    if seq in picked:
                        found.setdefault(seq, record)
        return found
    finally:
        consumer.close()


def compare(picked: dict[int, dict], found: dict[int, object]) -> list[str]:
    """유형별 결과 줄. 실패가 있으면 줄이 FAIL로 시작한다."""
    lines = []
    for row_id, item in sorted(picked.items()):
        expected, record = item["expected"], found.get(row_id)
        if expected is None:
            status = "OK 보내지 않음" if record is None else "FAIL 보내면 안 되는 행이 발행됨"
        elif record is None:
            status = "FAIL Kafka에 없음"
        else:
            headers = dict(record.headers() or ())
            key = None if record.key() is None else record.key().decode()
            problems = [
                name
                for name, same in (
                    ("topic", record.topic() == expected["topic"]),
                    ("key", key == expected["key"]),
                    ("value", record.value() == expected["value"]),
                    (
                        "headers",
                        all(headers.get(h) == v.encode() for h, v in expected["headers"].items()),
                    ),
                )
                if not same
            ]
            status = f"FAIL {','.join(problems)} 다름" if problems else f"OK {record.topic()}"
        lines.append(f"{status} | {item['label']} | id {row_id}")
    return lines


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--since-id", type=int, required=True)
    parser.add_argument("--per-type", type=int, default=3)
    parser.add_argument("--timeout", type=float, default=120)
    args = parser.parse_args()
    publisher = load_publisher()
    from tmi_sns.common.event_log import client_config
    from tmi_sns.db.session import engine

    with engine.connect() as db:
        picked = sample(db, publisher, args.since_id, args.per_type)
    if not picked:
        print(f"id >= {args.since_id}인 행이 없습니다.")
        return 1
    lines = compare(picked, fetch(client_config(), picked, args.timeout))
    print("\n".join(lines))
    failed = sum(line.startswith("FAIL") for line in lines)
    print(f"표본 {len(lines)}건, 실패 {failed}건")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
