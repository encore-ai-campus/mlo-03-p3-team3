"""Outbox 기록 (BE-CORE-06).

서비스 함수의 트랜잭션 안에서만 호출한다. commit 전에 롤백되면 이벤트도 함께 사라진다.
payload에 이메일·비밀번호·토큰·원시 검색어·원시 IP를 넣지 않는다(팀 가이드라인 §6).
"""

import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from tmi_sns.db.base import utcnow
from tmi_sns.modules.events.models import EventOutbox

_FORBIDDEN_KEYS = {"email", "password", "password_hash", "token", "ip", "query"}
ACTIVITY_ENVELOPE = "activity_event"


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


def write_activity(db: Session, message: dict[str, Any]) -> EventOutbox:
    """행동 이벤트의 기존 메시지와 클라이언트 UUID를 보존한다."""
    event = write_event(
        db,
        message["event_type"],
        message["aggregate_type"],
        message["aggregate_id"],
        message["payload"],
        message["schema_version"],
    )
    event.event_id = message["event_id"]
    event.payload = {ACTIVITY_ENVELOPE: message}
    return event


def accept_activity(db: Session, message: dict[str, Any]) -> bool:
    """재전송은 기존 UUID에 합류하며, 수집 성공은 DB 커밋을 기다린다."""
    try:
        write_activity(db, message)
        db.commit()
    except IntegrityError:
        db.rollback()
        existing = db.scalar(select(EventOutbox).where(EventOutbox.event_id == message["event_id"]))
        other = existing.payload.get(ACTIVITY_ENVELOPE) if existing is not None else None
        db.rollback()
        if other is None:
            raise
        return all(
            other[field] == message[field] for field in ("event_type", "aggregate_id", "payload")
        )
    return True
