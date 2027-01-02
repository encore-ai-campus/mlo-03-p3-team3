"""event_outbox에 쌓인 업무 이벤트를 Kafka로 보낸다 (#243, docs/design/kafka-event-spec.md §7).

  python data-pipelines/ingestion/kafka/publisher.py

- Kafka가 받았다고 확인한 행만 published_at을 채운다. 그 전에 꺼지면 같은 event_id로 다시 보낸다.
- 여러 곳에서 켜도 하나만 보내고 나머지는 기다린다(MariaDB 이름 잠금).
- 보낸 행은 7일, 본문이 있는 채팅은 1일 뒤에 지운다.
- 본문이 들어 있으므로 이벤트 내용은 로그에 남기지 않는다.
"""

import json
import logging
import signal
import sys
import time
from collections.abc import Callable
from datetime import datetime, timedelta
from pathlib import Path
from socket import gethostname
from threading import Event
from typing import Any, NamedTuple

from confluent_kafka import Consumer, KafkaException, TopicPartition
from sqlalchemy import and_, delete, not_, or_, select, text, tuple_, update
from sqlalchemy.engine import Connection
from sqlalchemy.exc import SQLAlchemyError

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "services/sns/backend"))

from tmi_sns.common.event_log import client_config
from tmi_sns.common.outbox import ACTIVITY_ENVELOPE
from tmi_sns.core.config import settings
from tmi_sns.db.base import utcnow
from tmi_sns.db.session import engine
from tmi_sns.modules.events.models import EventOutbox

logger = logging.getLogger("outbox-publisher")


class Route(NamedTuple):
    topic: str
    key: str | None  # 순서를 지킬 단위가 되는 payload 필드. 없으면 aggregate_id


OPS = Route("tmi.ops.recorded.v1", None)
# event_type의 앞부분으로 고른다. 좋아요·북마크도 aggregate_type이 post라 그것으로는 나눌 수 없다.
ROUTES = {
    "post": Route("tmi.posts.changed.v1", "post_id"),
    "comment": Route("tmi.comments.changed.v1", "post_id"),
    "message": Route("tmi.chat.changed.v1", "room_id"),
    "like": Route("tmi.activity.recorded.v1", "user_id"),
    "bookmark": Route("tmi.activity.recorded.v1", "user_id"),
    "repost": Route("tmi.activity.recorded.v1", "user_id"),
    "follow": Route("tmi.activity.recorded.v1", "follower_id"),
    "account": OPS,
    "block": OPS,
    "report": OPS,
    "moderation": OPS,
}
CONTENT = ("post", "comment")  # 버전 1에는 내용이 없어 받는 쪽이 쓸 수 없다.
SKIPPED = "skipped: schema_version 1"
# #147보다 오래된 검색 기록은 현재 행동 이벤트 형식이 아니므로 보내지 않는다.
MOVED = "search.completed"
SKIPPED_MOVED = "skipped: sent by the api"

CDC_ACTIVITY_TYPES = (
    "ad.clicked",
    "ad.exposed",
    "ad.hidden",
    "ad.served",
    "ad.viewed",
    "feed.served",
    "post.exposed",
    "post.interest_restored",
    "post.not_interested",
    "post.viewed",
    "search.completed",
    "search.refined",
    "search.result_clicked",
    "search.served",
    "video.watched",
)
CDC_BUSINESS_TYPES = (
    "bookmark.added",
    "bookmark.removed",
    "follow.created",
    "follow.removed",
    "like.added",
    "like.removed",
    "message.created",
    "message.updated",
    "message.deleted",
)
CDC_COMMENT_TYPES = (
    "comment.created",
    "comment.updated",
    "comment.hidden",
    "comment.restored",
    "comment.deleted",
)

BATCH = 200
IDLE_SECONDS = 0.5
# 도착 확인을 모으는 시간. Debezium이 모두 보낼 때만 길게 모아 읽은 위치를 덜 저장한다.
ACK_SECONDS = 5
RETRY_SECONDS = 5
REPORT_SECONDS = 60
CLEAN_SECONDS = 600
KEEP, KEEP_CHAT = timedelta(days=7), timedelta(days=1)
LOCK_NAME = "tmi-outbox-publisher"
CDC_ACK_GROUP = "tmi-outbox-cdc-ack"
CDC_TOPICS = (
    "tmi.activity.recorded.v1",
    "tmi.comments.changed.v1",
    "tmi.chat.changed.v1",
)
# OUTBOX_CDC_ALL_MIN_ID부터는 글·운영 이벤트도 Debezium이 보낸다.
CDC_ALL_TOPICS = (*CDC_TOPICS, "tmi.posts.changed.v1", "tmi.ops.recorded.v1")


def kind(event_type: str) -> str:
    return event_type.split(".", 1)[0]


def skipped(row) -> str | None:
    """보내지 않고 끝낼 행의 이유. Debezium(infra/debezium)도 같은 행을 보내지 않는다."""
    if row.event_type in CDC_ACTIVITY_TYPES and ACTIVITY_ENVELOPE in row.payload:
        return None
    if row.event_type == MOVED:
        return SKIPPED_MOVED
    if row.schema_version == 1 and kind(row.event_type) in CONTENT:
        return SKIPPED
    return None


def message(row) -> dict[str, Any]:
    """produce()에 넘길 값. 메시지 모양은 명세 §3."""
    if row.event_type in CDC_ACTIVITY_TYPES and ACTIVITY_ENVELOPE in row.payload:
        activity = row.payload[ACTIVITY_ENVELOPE]
        actor = activity["payload"]["user_id"]
        return {
            "topic": "tmi.activity.recorded.v1",
            "key": None if actor is None else str(actor),
            "value": json.dumps(
                activity, ensure_ascii=False, separators=(",", ":")
            ).encode(),
            "headers": {
                "event_type": row.event_type,
                "schema_version": str(row.schema_version),
            },
        }
    route = ROUTES.get(kind(row.event_type), OPS)
    event = {
        "event_id": row.event_id,
        "event_seq": row.id,
        "event_type": row.event_type,
        "schema_version": row.schema_version,
        "occurred_at": row.occurred_at.isoformat(timespec="milliseconds") + "Z",
        "aggregate_type": row.aggregate_type,
        "aggregate_id": row.aggregate_id,
        "payload": row.payload,
    }
    return {
        "topic": route.topic,
        "key": str(row.payload[route.key] if route.key else row.aggregate_id),
        "value": json.dumps(event, ensure_ascii=False, separators=(",", ":")).encode(),
        "headers": {
            "event_type": row.event_type,
            "schema_version": str(row.schema_version),
        },
    }


def mark(db: Connection, ids: list[int], **values) -> None:
    if ids:
        db.execute(update(EventOutbox).where(EventOutbox.id.in_(ids)).values(**values))


def publish_batch(
    db: Connection, producer, stopping: Callable[[], bool]
) -> tuple[int, int]:
    """오래된 것부터 한 묶음을 보낸다. (처리한 수, 보내지 못한 수)"""
    table = EventOutbox.__table__
    query = select(table).where(table.c.published_at.is_(None))
    if minimum := settings.outbox_cdc_min_id:
        cdc_events = or_(
            and_(
                table.c.schema_version == 2, table.c.event_type.in_(CDC_COMMENT_TYPES)
            ),
            and_(
                table.c.schema_version == 1,
                or_(
                    table.c.event_type.in_(CDC_BUSINESS_TYPES),
                    and_(
                        table.c.event_type.in_(CDC_ACTIVITY_TYPES),
                        table.c.payload[ACTIVITY_ENVELOPE]["event_id"]
                        .as_string()
                        .is_not(None),
                    ),
                ),
            ),
        )
        query = query.where(not_(and_(table.c.id >= minimum, cdc_events)))
    if every := settings.outbox_cdc_all_min_id:
        query = query.where(table.c.id < every)
    rows = db.execute(query.order_by(table.c.id).limit(BATCH)).all()
    ignored, moved, sent, failed = [], [], [], {}
    for row in rows:
        if reason := skipped(row):
            (moved if reason == SKIPPED_MOVED else ignored).append(row.id)
            continue

        def delivered(error, _message, row_id=row.id):
            if error is None:
                sent.append(row_id)
            else:
                failed.setdefault(error.name(), []).append(row_id)

        producer.produce(**message(row), on_delivery=delivered)

    started = reported = time.monotonic()
    while waiting := producer.flush(1):
        if stopping():
            break  # 확인받지 못한 행은 그대로 남아 다음에 다시 보낸다.
        if time.monotonic() - reported >= REPORT_SECONDS:
            reported = time.monotonic()
            logger.error(
                "Kafka가 %d초째 받지 않음: %d건 대기",
                time.monotonic() - started,
                waiting,
            )

    attempts = EventOutbox.attempts + 1
    mark(db, sent, published_at=utcnow(), attempts=attempts, last_error=None)
    mark(db, ignored, published_at=utcnow(), last_error=SKIPPED)
    mark(db, moved, published_at=utcnow(), last_error=SKIPPED_MOVED)
    for reason, ids in failed.items():
        # 권한이나 토픽이 없을 때다. 설정을 고치면 이어서 보낸다.
        mark(db, ids, attempts=attempts, last_error=reason)
        logger.error("Kafka가 거절함: %d건, 이유 %s", len(ids), reason)
    return len(sent) + len(ignored) + len(moved), sum(map(len, failed.values()))


def clean(db: Connection, now: datetime) -> int:
    """보관 기간이 지난 행을 지운다. 아직 보내지 않은 행은 오래돼도 남긴다."""
    deleted = 0
    for condition in (
        [EventOutbox.published_at < now - KEEP],
        [
            EventOutbox.published_at < now - KEEP_CHAT,
            EventOutbox.aggregate_type == "message",
        ],
    ):
        while ids := db.scalars(
            select(EventOutbox.id).where(*condition).limit(1000)
        ).all():
            db.execute(delete(EventOutbox).where(EventOutbox.id.in_(ids)))
            deleted += len(ids)
    return deleted


def connect_cdc_ack() -> Consumer:
    consumer = Consumer(
        client_config()
        | {
            "group.id": CDC_ACK_GROUP,
            "enable.auto.commit": False,
            "auto.offset.reset": "earliest",
        }
    )
    topics = CDC_ALL_TOPICS if settings.outbox_cdc_all_min_id else CDC_TOPICS
    consumer.subscribe(list(topics))
    return consumer


def mark_cdc_delivered(db: Connection, consumer: Consumer) -> None:
    """Kafka에 이미 도착한 행만 확인한다. 값은 읽거나 다시 발행하지 않는다."""
    delivered = []
    offsets = {}
    # Python도 보내는 동안에는 발행이 늦어지지 않게 짧게 기다린다.
    wait = ACK_SECONDS if settings.outbox_cdc_all_min_id else 0.1
    for record in consumer.consume(num_messages=BATCH, timeout=wait):
        if error := record.error():
            raise KafkaException(error)
        headers = dict(record.headers() or ())
        if "outbox_id" in headers and "outbox_event_id" in headers:
            row_id = int(headers["outbox_id"])
            if settings.outbox_cdc_min_id <= row_id < 2**64:
                delivered.append((row_id, headers["outbox_event_id"].decode("ascii")))
        topic, partition = record.topic(), record.partition()
        offsets[topic, partition] = TopicPartition(
            topic, partition, record.offset() + 1
        )
    if delivered:
        db.execute(
            update(EventOutbox)
            .where(
                EventOutbox.published_at.is_(None),
                tuple_(EventOutbox.id, EventOutbox.event_id).in_(delivered),
            )
            .values(published_at=utcnow(), last_error=None)
        )
    if offsets:
        # DB 기록 뒤에만 확인용 그룹 위치를 전진시킨다. 재처리는 멱등이다.
        for partition in consumer.commit(offsets=list(offsets.values()), asynchronous=False):
            if partition.error is not None:
                raise KafkaException(partition.error)


def connect():
    from confluent_kafka import Producer

    return Producer(
        {
            "client.id": f"tmi-publisher-{gethostname()}",
            "enable.idempotence": True,
            "acks": "all",
            # Java·Logstash와 같은 키를 같은 파티션으로 보낸다.
            "partitioner": "murmur2_random",
            "compression.type": "lz4",
            "linger.ms": 5,
            # 시간이 다 됐다고 앞의 이벤트만 빠지면 순서가 바뀐다. Kafka가 돌아올 때까지 기다린다.
            "message.timeout.ms": 0,
        }
        | client_config(),
        logger=logger,
    )


def run(db: Connection, producer, stop: Event, cdc_ack: Consumer | None = None) -> None:
    cleaned, reported, total = -CLEAN_SECONDS, time.monotonic(), 0
    while not stop.is_set():
        if cdc_ack is not None:
            mark_cdc_delivered(db, cdc_ack)
        done, failed = publish_batch(db, producer, stop.is_set)
        total += done
        now = time.monotonic()
        if total and now - reported >= REPORT_SECONDS:
            logger.info("%d건을 보냄", total)
            reported, total = now, 0
        if now - cleaned >= CLEAN_SECONDS:
            cleaned = now
            if deleted := clean(db, utcnow()):
                logger.info("보관 기간이 지난 %d건을 지움", deleted)
        if failed:
            stop.wait(RETRY_SECONDS)
        elif not done:
            stop.wait(IDLE_SECONDS)


def wait_for_turn(db: Connection, stop: Event) -> bool:
    """다른 발행기가 끝날 때까지 기다린다. 잠금은 이 DB 연결이 끊기면 저절로 풀린다."""
    waiting = False
    while not stop.is_set():
        if db.scalar(text("SELECT GET_LOCK(:n, 2)"), {"n": LOCK_NAME}) == 1:
            return True
        if not waiting:
            waiting = True
            logger.info("다른 발행기가 보내고 있어 기다립니다.")
    return False


def main() -> int:
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s"
    )
    if engine is None or not settings.kafka_bootstrap_servers:
        logger.error("DATABASE_URL과 KAFKA_BOOTSTRAP_SERVERS를 설정하세요.")
        return 2
    stop = Event()
    for name in (signal.SIGTERM, signal.SIGINT):
        signal.signal(name, lambda *_: stop.set())
    try:
        # 잠금과 조회·기록에 같은 연결을 쓴다. 연결이 끊기면 잠금도 풀리므로 여기서 끝낸다.
        with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as db:
            if wait_for_turn(db, stop):
                logger.info("발행을 시작합니다.")
                cdc_ack = connect_cdc_ack() if settings.outbox_cdc_min_id else None
                try:
                    run(db, connect(), stop, cdc_ack)
                finally:
                    if cdc_ack is not None:
                        cdc_ack.close()
    except SQLAlchemyError as error:
        logger.error("중단: DB 오류 %s", type(error).__name__)
        return 1
    except KafkaException as error:
        logger.error("중단: Kafka 전달 확인 오류 %s", error.args[0].name())
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
