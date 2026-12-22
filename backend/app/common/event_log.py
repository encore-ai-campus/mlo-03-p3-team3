"""행동 이벤트 기록 (BE-EVT-01의 Kafka 연결 전 대체).

열람·검색·클릭처럼 업무 데이터를 바꾸지 않는 이벤트는 outbox에 쓰지 않는다
(docs/planning/sns-service-plan.md).
Kafka를 연결하기 전까지 한 줄짜리 JSON을 표준 출력으로 남긴다. 연결할 때 이 모듈만 바꾼다.
"""

import json
import logging
import sys
import uuid
from typing import Any

from app.common.outbox import check_payload
from app.db.base import utcnow

logger = logging.getLogger("app.events")
if not logger.handlers:
    # uvicorn은 자기 로거만 설정하므로, 처리기를 직접 달지 않으면 INFO 로그가 버려진다.
    _handler = logging.StreamHandler(sys.stdout)
    _handler.setFormatter(logging.Formatter("%(message)s"))
    logger.addHandler(_handler)
    logger.setLevel(logging.INFO)


def log_event(
    event_type: str,
    aggregate_type: str,
    aggregate_id: int,
    payload: dict[str, Any],
    schema_version: int = 1,
) -> None:
    check_payload(payload)
    event = {
        "event_id": str(uuid.uuid4()),
        "event_type": event_type,
        "schema_version": schema_version,
        "aggregate_type": aggregate_type,
        "aggregate_id": aggregate_id,
        "occurred_at": utcnow().isoformat(timespec="milliseconds") + "Z",
        "payload": payload,
    }
    logger.info(json.dumps(event, ensure_ascii=False, separators=(",", ":")))
