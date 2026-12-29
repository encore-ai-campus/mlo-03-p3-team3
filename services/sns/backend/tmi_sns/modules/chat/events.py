"""채팅 메시지 이벤트 (docs/design/event-log.md).

채팅 본문은 이 이벤트에만 담고 로그와 다른 이벤트에는 넣지 않는다.
대화방 행을 잠근 뒤에 호출해야 이벤트 번호 순서가 방 안의 순서와 같다.
"""

from sqlalchemy.orm import Session

from tmi_sns.common.outbox import write_event
from tmi_sns.common.schemas import UtcTimestamp
from tmi_sns.modules.chat.models import ChatMessage
from tmi_sns.modules.posts.events import Payload


class MessagePayload(Payload):
    """전송을 취소하면 message_type은 deleted, body·ref_id는 null."""

    message_id: int
    room_id: int
    seq: int
    sender_id: int
    message_type: str
    body: str | None
    ref_id: int | None
    reply_to_id: int | None
    created_at: UtcTimestamp


def record_message(db: Session, event_type: str, message: ChatMessage) -> None:
    db.flush()  # 새 메시지의 번호는 저장할 때 정해진다.
    payload = MessagePayload(
        message_id=message.id,
        room_id=message.room_id,
        seq=message.seq,
        sender_id=message.sender_id,
        message_type=message.message_type,
        body=message.body,
        ref_id=message.ref_id,
        reply_to_id=message.reply_to_id,
        created_at=message.created_at,
    )
    write_event(db, event_type, "message", message.id, payload.model_dump())
