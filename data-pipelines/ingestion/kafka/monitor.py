"""발행기와 컨슈머가 멈추거나 밀렸는지 Prometheus 지표로 보여 준다 (#252).

  python data-pipelines/ingestion/kafka/monitor.py --group tmi-mongo-chat --group tmi-mongo-comments

- 발행기나 컨슈머가 죽어도 알 수 있게 따로 켠다. MariaDB와 Kafka를 조회만 한다.
- Kafka 지표 이름은 kafka_exporter와 같다. 이벤트 내용은 읽지 않는다.
- 조회하지 못한 값은 0으로 채우지 않고 내보내지 않는다. tmi_pipeline_source_up이 0이 된다.
"""

import argparse
import logging
import sys
from collections.abc import Callable, Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from itertools import groupby
from pathlib import Path

from sqlalchemy import func, select, text
from sqlalchemy.engine import Connection, Engine

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "backend"))

from app.common.event_log import client_config
from app.core.config import settings
from app.db.base import utcnow
from app.db.session import engine
from app.modules.events.models import EventOutbox

logger = logging.getLogger("pipeline-monitor")

PUBLISHER_LOCK = "tmi-outbox-publisher"  # publisher.py의 LOCK_NAME과 같다.
DLQ = "tmi.dlq.quarantined.v1"
# 받는 곳과 토픽 (docs/design/kafka-event-spec.md §4)
GROUPS = {
    "tmi-es-posts": "tmi.posts.changed.v1",
    "tmi-mongo-posts": "tmi.posts.changed.v1",
    "tmi-mongo-comments": "tmi.comments.changed.v1",
    "tmi-mongo-chat": "tmi.chat.changed.v1",
    "tmi-mongo-activity": "tmi.activity.recorded.v1",
}
KAFKA_SECONDS = 5

Sample = tuple[str, dict[str, str | int], float]


def outbox(db: Connection) -> Iterator[Sample]:
    count, oldest, rejected = db.execute(
        select(
            func.count(), func.min(EventOutbox.occurred_at), func.count(EventOutbox.last_error)
        ).where(EventOutbox.published_at.is_(None))
    ).one()
    age = (utcnow() - oldest).total_seconds() if oldest else 0
    yield "tmi_outbox_pending", {}, count
    yield "tmi_outbox_oldest_seconds", {}, max(age, 0)
    yield "tmi_outbox_rejected", {}, rejected


def publisher(db: Connection) -> Iterator[Sample]:
    """발행기는 켜져 있는 동안 이름 잠금을 쥔다. 보낼 이벤트가 없을 때 멈춰도 알 수 있다."""
    owner = db.scalar(text("SELECT IS_USED_LOCK(:n)"), {"n": PUBLISHER_LOCK})
    yield "tmi_outbox_publisher_up", {}, owner is not None


def read_database(db_engine: Engine) -> list[Sample]:
    with db_engine.connect() as db:
        return [*outbox(db), *publisher(db)]


def read_kafka(admin, groups: list[str]) -> list[Sample]:
    from confluent_kafka import ConsumerGroupTopicPartitions, TopicPartition
    from confluent_kafka.admin import OffsetSpec

    wait = {"request_timeout": KAFKA_SECONDS}
    partitions = []
    for topic in sorted({GROUPS[group] for group in groups} | {DLQ}):
        found = admin.list_topics(topic, timeout=KAFKA_SECONDS).topics[topic]
        if found.error is not None:
            raise RuntimeError(f"{topic}: {found.error.name()}")
        partitions += [TopicPartition(topic, number) for number in found.partitions]

    def offsets(spec) -> dict[tuple[str, int], int]:
        result = admin.list_offsets(dict.fromkeys(partitions, spec), **wait)
        return {(p.topic, p.partition): f.result().offset for p, f in result.items()}

    first, last = offsets(OffsetSpec.earliest()), offsets(OffsetSpec.latest())
    samples: list[Sample] = [
        ("kafka_topic_partition_current_offset", {"topic": topic, "partition": number}, offset)
        for (topic, number), offset in last.items()
    ]
    # 오래된 메시지가 지워져도 끝 번호는 줄지 않으므로 지금까지 격리된 수가 된다.
    quarantined = sum(offset for (topic, _), offset in last.items() if topic == DLQ)
    samples.append(("tmi_quarantine_events_total", {}, quarantined))

    members = admin.describe_consumer_groups(groups, **wait)
    for group in groups:
        topic = GROUPS[group]
        labels = {"consumergroup": group}
        alive = len(members[group].result().members)
        samples.append(("kafka_consumergroup_members", labels, alive))
        own = [TopicPartition(p.topic, p.partition) for p in partitions if p.topic == topic]
        request = [ConsumerGroupTopicPartitions(group, own)]
        committed = admin.list_consumer_group_offsets(request, **wait)[group].result()
        for p in committed.topic_partitions:
            if p.error is not None:
                raise RuntimeError(f"{group}: {p.error.name()}")
            # 아직 읽은 적이 없으면 음수다. 컨슈머는 남아 있는 첫 메시지부터 읽는다.
            position = max(p.offset, first[topic, p.partition])
            where = labels | {"topic": topic, "partition": p.partition}
            lag = max(last[topic, p.partition] - position, 0)
            samples.append(("kafka_consumergroup_current_offset", where, position))
            samples.append(("kafka_consumergroup_lag", where, lag))
    return samples


def collect(sources: dict[str, Callable[[], list[Sample]]]) -> list[Sample]:
    samples: list[Sample] = []
    for name, read in sources.items():
        try:
            found, up = read(), 1
        except Exception as error:  # noqa: BLE001
            # 한쪽이 멈춰도 다른 쪽은 계속 보여 준다. 오류에 접속 정보가 있을 수 있어 종류만 남긴다.
            found, up = [], 0
            logger.error("%s 상태를 읽지 못함: %s", name, type(error).__name__)
        samples += [*found, ("tmi_pipeline_source_up", {"source": name}, up)]
    return samples


def render(samples: list[Sample]) -> str:
    """Prometheus 텍스트 형식. 같은 이름은 한데 모여 있어야 한다."""
    lines = []
    for name, same in groupby(sorted(samples, key=lambda sample: sample[0]), lambda s: s[0]):
        lines.append(f"# TYPE {name} {'counter' if name.endswith('_total') else 'gauge'}")
        for _, labels, value in same:
            inside = ",".join(f'{key}="{label}"' for key, label in labels.items())
            lines.append(f"{name}{{{inside}}} {round(float(value), 3)}")
    return "\n".join(lines) + "\n"


def handler(sources: dict[str, Callable[[], list[Sample]]]) -> type[BaseHTTPRequestHandler]:
    class Metrics(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            if self.path != "/metrics":
                self.send_error(404)
                return
            body = render(collect(sources)).encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; version=0.0.4; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_args) -> None:
            pass  # 15초마다 오는 조회를 기록하지 않는다.

    return Metrics


def main() -> int:
    parser = argparse.ArgumentParser(description="발행기와 컨슈머 상태를 지표로 보여 준다.")
    parser.add_argument(
        "--group", action="append", required=True, choices=GROUPS, help="운영에서 켠 컨슈머 그룹"
    )
    parser.add_argument("--host", default="127.0.0.1", help="받을 주소")
    parser.add_argument("--port", type=int, default=9464)
    args = parser.parse_args()
    if engine is None or not settings.kafka_bootstrap_servers:
        parser.error("DATABASE_URL과 KAFKA_BOOTSTRAP_SERVERS를 설정하세요.")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    from confluent_kafka.admin import AdminClient

    config = client_config() | {"log_level": 0}
    groups = list(dict.fromkeys(args.group))
    sources = {
        "mariadb": lambda: read_database(engine),
        # Kafka가 다시 켜진 뒤 쓰던 연결이 회복되지 않는 일이 있어 매번 새로 연결한다.
        "kafka": lambda: read_kafka(AdminClient(config), groups),
    }
    with ThreadingHTTPServer((args.host, args.port), handler(sources)) as server:
        logger.info("http://%s:%d/metrics", args.host, args.port)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
