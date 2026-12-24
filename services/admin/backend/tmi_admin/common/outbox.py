"""Outbox 기록 (BE-CORE-06).

서비스 함수의 트랜잭션 안에서만 호출한다. commit 전에 롤백되면 이벤트도 함께 사라진다.
payload에 이메일·비밀번호·토큰·원시 검색어·원시 IP를 넣지 않는다(팀 가이드라인 §6).
"""

import uuid
from typing import Any

from sqlalchemy.orm import Session

from tmi_admin.db.base import utcnow
from tmi_admin.modules.events.models import EventOutbox

_FORBIDDEN_KEYS = {"email", "password", "password_hash", "token", "ip", "query"}


def check_payload(payload: dict[str, Any]) -> None:
    leaked = _FORBIDDEN_KEYS & payload.keys()
    if leaked:
        raise ValueError(f"이벤트에 넣을 수 없는 필드: {sorted(leaked)}")


def write_event(
    db: Session,
    event_type: str,
    aggregate_type: str,
    aggregate_id: int,
    payload: dict[str, Any],
    schema_version: int = 1,
) -> EventOutbox:
    check_payload(payload)
    event = EventOutbox(
        event_id=str(uuid.uuid4()),
        event_type=event_type,
        schema_version=schema_version,
        aggregate_type=aggregate_type,
        aggregate_id=aggregate_id,
        payload=payload,
        occurred_at=utcnow(),
    )
    db.add(event)
    return event
