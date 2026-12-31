"""Kafka에서 MongoDB로 적재하는 동기 처리 루프."""

import json
import logging
import os
import signal
from threading import Event
from time import monotonic, sleep

from confluent_kafka import Consumer, Producer, TopicPartition
from pymongo import MongoClient
from pymongo.errors import ConnectionFailure, PyMongoError

DLQ_TOPIC = "tmi.dlq.quarantined.v1"
FORMAT_ATTEMPTS = 3
BATCH_SIZE = 200
BATCH_SECONDS = 20
# 한 묶음을 모으는 시간. 묶음마다 읽은 위치를 저장하므로 짧으면 저장이 잦아진다.
# 종료 신호도 이 시간만큼 늦게 처리될 수 있다.
POLL_SECONDS = 5
DLQ_TIMEOUT_MS = 5_000
logger = logging.getLogger(__name__)


class InvalidEvent(Exception):
    """격리 사유로 쓸 고정 오류 코드만 받는다."""


class ConsumerError(RuntimeError):
    """접속 정보나 레코드를 포함하지 않는 컨슈머 오류."""


def kafka_config() -> dict:
    """기존 Kafka 환경변수와 접속 형식을 사용한다."""
    servers = os.environ.get("KAFKA_BOOTSTRAP_SERVERS")
    protocol = os.environ.get("KAFKA_SECURITY_PROTOCOL", "PLAINTEXT")
    mechanism = os.environ.get("KAFKA_SASL_MECHANISM", "SCRAM-SHA-512")
    username = os.environ.get("KAFKA_USERNAME")
    password = os.environ.get("KAFKA_PASSWORD")
    ca_file = os.environ.get("KAFKA_CA_FILE")
    if not servers or protocol not in {"PLAINTEXT", "SSL", "SASL_PLAINTEXT", "SASL_SSL"}:
        raise ConsumerError("Kafka 주소 또는 접속 방식 설정을 확인하세요.")
    sasl = protocol.startswith("SASL_")
    if (sasl and not (username and password)) or (not sasl and (username or password)):
        raise ConsumerError("Kafka 인증 설정을 확인하세요.")
    if sasl and mechanism not in {"PLAIN", "SCRAM-SHA-256", "SCRAM-SHA-512"}:
        raise ConsumerError("Kafka SASL 방식을 확인하세요.")

    config = {"bootstrap.servers": servers, "security.protocol": protocol, "log_level": 0}
    if sasl:
        config.update(
            {"sasl.mechanism": mechanism, "sasl.username": username, "sasl.password": password}
        )
    if protocol.endswith("SSL") and ca_file:
        config["ssl.ca.location"] = ca_file
    return config


def consumer_client(config: dict, group: str) -> Consumer:
    return Consumer(
        config
        | {
            "group.id": group,
            "enable.auto.commit": False,
            "enable.auto.offset.store": False,
            "allow.auto.create.topics": False,
            "auto.offset.reset": "earliest",
        }
    )


def quarantine_client(config: dict) -> Producer:
    return Producer(
        config
        | {
            "enable.idempotence": True,
            "acks": "all",
            "allow.auto.create.topics": False,
            "message.timeout.ms": DLQ_TIMEOUT_MS,
        }
    )


def quarantine(producer, message, reason: str) -> None:
    metadata = {
        "topic": message.topic(),
        "partition": message.partition(),
        "offset": message.offset(),
        "error_type": reason,
    }
    acknowledged = False

    def delivered(error, _message):
        nonlocal acknowledged
        acknowledged = error is None

    producer.produce(DLQ_TOPIC, value=json.dumps(metadata).encode(), on_delivery=delivered)
    if producer.flush(DLQ_TIMEOUT_MS / 1000 + 1) or not acknowledged:
        raise ConsumerError("격리 메시지의 Kafka 저장을 확인하지 못했습니다.")
    logger.warning("이벤트를 격리했습니다. %s", metadata)


def process_record(message, handler, producer) -> None:
    for _ in range(FORMAT_ATTEMPTS):
        try:
            handler(message)
        except InvalidEvent as exc:
            reason = str(exc)
        else:
            return
    quarantine(producer, message, reason)


def process_batch(consumer, producer, messages, handler, stopping) -> bool:
    """파티션별 성공 구간을 커밋하고 미처리 레코드는 다음 읽기에서 재시도한다."""
    completed = {}
    rewind = {}
    retrying = False
    deadline = monotonic() + BATCH_SECONDS
    for message in messages:
        if message.error() is not None:
            raise ConsumerError("Kafka 레코드를 읽지 못했습니다.")
        partition = (message.topic(), message.partition())
        if partition in rewind:
            continue
        if stopping() or monotonic() >= deadline:
            rewind[partition] = message.offset()
            continue
        try:
            process_record(message, handler, producer)
        except PyMongoError as exc:
            if not (
                isinstance(exc, ConnectionFailure)
                or exc.timeout
                or exc.has_error_label("RetryableWriteError")
            ):
                raise
            rewind[partition] = message.offset()
            retrying = True
            logger.warning(
                "MongoDB 쓰기 또는 확인을 재시도합니다. 파티션=%d 오프셋=%d",
                message.partition(),
                message.offset(),
            )
        else:
            completed[partition] = message.offset() + 1

    if completed:
        offsets = [TopicPartition(*partition, offset) for partition, offset in completed.items()]
        committed = consumer.commit(offsets=offsets, asynchronous=False)
        if any(partition.error is not None for partition in committed):
            raise ConsumerError("Kafka 파티션의 커밋을 확인하지 못했습니다.")

    if not stopping():
        for partition, offset in rewind.items():
            consumer.seek(TopicPartition(*partition, offset))
    return retrying


def run(consumer, producer, topic: str, handler, stopping) -> None:
    try:
        consumer.subscribe([topic])
        while not stopping():
            # 다음 consume에서 리밸런스 콜백을 처리하기 전에 현재 묶음의 동기 커밋을 끝낸다.
            messages = consumer.consume(num_messages=BATCH_SIZE, timeout=POLL_SECONDS)
            if process_batch(consumer, producer, messages, handler, stopping):
                sleep(1)
    finally:
        consumer.close()


def serve(label: str, group: str, topic: str, open_store) -> int:
    """컨슈머 하나를 종료 신호까지 실행한다. open_store는 MongoDB 연결로 저장 함수를 만든다."""
    logging.basicConfig(level=logging.INFO)
    stopping = Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stopping.set())
    uri = os.environ.get("MONGODB_URI")
    if not uri:
        logger.error("MONGODB_URI 환경변수가 필요합니다.")
        return 1
    try:
        config = kafka_config()
        with MongoClient(uri, timeoutMS=3_000) as client:
            store = open_store(client)
            producer = quarantine_client(config)
            run(consumer_client(config, group), producer, topic, store, stopping.is_set)
    except ConsumerError as exc:
        logger.error("%s", exc)
        return 1
    except Exception:  # noqa: BLE001
        # 라이브러리 예외에는 접속 주소나 레코드 값이 포함될 수 있다.
        logger.error(
            "%s 이벤트 컨슈머가 중단됐습니다. 접속 설정과 Kafka·MongoDB 상태를 확인하세요.", label
        )
        return 1
    return 0
