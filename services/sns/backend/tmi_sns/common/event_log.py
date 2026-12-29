"""행동 이벤트 기록 (docs/design/kafka-event-spec.md §6.4).

열람·검색·클릭처럼 업무 데이터를 바꾸지 않는 이벤트는 outbox에 쓰지 않고 Kafka로 바로 보낸다.
KAFKA_BOOTSTRAP_SERVERS가 없으면 한 줄짜리 JSON을 표준 출력으로 남긴다.
"""

import json
import logging
import math
import sys
import time
import uuid
from socket import gethostname
from threading import Lock
from typing import Any

from sqlalchemy.orm import Session

from tmi_sns.common.outbox import check_payload, write_activity
from tmi_sns.core.config import Settings, settings
from tmi_sns.db.base import utcnow

TOPIC = "tmi.activity.recorded.v1"
FLUSH_SECONDS = 5
REPORT_SECONDS = 60

logger = logging.getLogger("app.events")
if not logger.handlers:
    # uvicorn은 자기 로거만 설정하므로, 처리기를 직접 달지 않으면 INFO 로그가 버려진다.
    _handler = logging.StreamHandler(sys.stdout)
    _handler.setFormatter(logging.Formatter("%(message)s"))
    logger.addHandler(_handler)
    logger.setLevel(logging.INFO)
errors = logging.getLogger("app.errors")


def client_config(source: Settings = settings) -> dict[str, Any]:
    """Kafka 접속 설정. 비밀번호가 들어 있으므로 로그에 남기지 않는다."""
    protocol = source.kafka_security_protocol
    config: dict[str, Any] = {
        "bootstrap.servers": source.kafka_bootstrap_servers,
        "security.protocol": protocol,
    }
    if protocol.startswith("SASL_"):
        config |= {
            "sasl.mechanism": source.kafka_sasl_mechanism,
            "sasl.username": source.kafka_username,
            "sasl.password": source.kafka_password,
        }
    if protocol.endswith("SSL") and source.kafka_ca_file:
        config["ssl.ca.location"] = source.kafka_ca_file
    return config


class KafkaSink:
    """전송 대기열에 넣고 바로 돌아온다. Kafka가 멈춰도 요청을 붙잡지 않는다."""

    def __init__(self, config: dict[str, Any]) -> None:
        from confluent_kafka import Producer

        self._producer = Producer(
            {
                "client.id": f"tmi-api-{gethostname()}",
                "enable.idempotence": True,
                "acks": "all",
                # Java·Spark와 같은 키를 같은 파티션으로 보낸다.
                "partitioner": "murmur2_random",
                "linger.ms": 50,
                "compression.type": "lz4",
                "message.timeout.ms": 30_000,
                "queue.buffering.max.messages": 10_000,
            }
            | config,
            logger=errors,
        )
        self.lost = 0
        # monotonic()은 컴퓨터를 켠 뒤의 시간이라, 0으로 두면 켠 지 1분 안의 첫 실패를 놓친다.
        self._reported = -math.inf

    def send(self, event: dict[str, Any], key: int | None) -> bool:
        """대기열이 가득 차 받지 못하면 False."""
        self._producer.poll(0)  # 앞서 보낸 것의 결과를 받아 대기열을 비운다.
        try:
            self._producer.produce(
                TOPIC,
                key=None if key is None else str(key),
                value=json.dumps(event, ensure_ascii=False, separators=(",", ":")).encode(),
                headers={
                    "event_type": event["event_type"],
                    "schema_version": str(event["schema_version"]),
                },
                on_delivery=self._delivered,
            )
        except BufferError:
            self._count_lost("대기열이 가득 참")
            return False
        return True

    def _delivered(self, error, _message) -> None:
        if error is not None:
            # 권한이 없으면 TOPIC_AUTHORIZATION_FAILED, 접속이나 로그인에 실패하면 _MSG_TIMED_OUT.
            self._count_lost(error.name())

    def _count_lost(self, reason: str) -> None:
        # 멈춘 동안 이벤트마다 로그를 남기지 않고, 모아서 1분에 한 번만 알린다.
        self.lost += 1
        if time.monotonic() - self._reported >= REPORT_SECONDS:
            self._reported = time.monotonic()
            errors.error(
                "행동 이벤트를 Kafka로 보내지 못함: 지금까지 %s건, 마지막 이유 %s",
                self.lost,
                reason,
            )

    def close(self) -> None:
        self._producer.flush(FLUSH_SECONDS)


_sink: KafkaSink | None = None
_lock = Lock()


def _kafka() -> KafkaSink | None:
    """처음 보낼 때 연결한다. 설정이 없으면 라이브러리도 불러오지 않는다."""
    global _sink
    if not settings.kafka_bootstrap_servers:
        return None
    with _lock:
        if _sink is None:
            _sink = KafkaSink(client_config())
        return _sink


def close() -> None:
    """서버를 끌 때 대기열에 남은 이벤트를 보낸다."""
    global _sink
    with _lock:
        if _sink is not None:
            _sink.close()
            _sink = None


def publish(event: dict[str, Any], key: int | None = None) -> bool:
    """받아들였으면 True. key가 같은 이벤트는 순서를 지킨다(회원 번호)."""
    check_payload(event["payload"])
    sink = _kafka()
    if sink is None:
        logger.info(json.dumps(event, ensure_ascii=False, separators=(",", ":")))
        return True
    return sink.send(event, key)


def log_event(
    event_type: str,
    aggregate_type: str,
    aggregate_id: int,
    payload: dict[str, Any],
    schema_version: int = 1,
    *,
    db: Session | None = None,
) -> None:
    """서버 행동을 기록한다. DB를 전달하면 업무 트랜잭션도 함께 완료한다."""
    now = utcnow().isoformat(timespec="milliseconds") + "Z"
    event = {
        "event_id": str(uuid.uuid4()),
        "event_type": event_type,
        "schema_version": schema_version,
        "occurred_at": now,
        "received_at": now,
        "aggregate_type": aggregate_type,
        "aggregate_id": aggregate_id,
        "payload": payload,
    }
    if db is not None:
        if settings.activity_outbox_enabled:
            write_activity(db, event)
            db.commit()
            return
        db.commit()
    publish(event, payload.get("user_id"))
