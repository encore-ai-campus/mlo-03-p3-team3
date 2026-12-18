from datetime import datetime

from sqlalchemy import BigInteger, ForeignKey, Index, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, BigId, TimestampMixin, UtcDateTime, utcnow
from app.modules.accounts.models import User


class ChatRoom(TimestampMixin, Base):
    """대화방 (ERD §5, 마이그레이션 014). updated_at은 마지막 메시지 시각으로 쓴다."""

    __tablename__ = "chat_rooms"
    __table_args__ = (Index("ix_chat_rooms_created_by", "created_by"),)

    id: Mapped[int] = mapped_column(BigId, primary_key=True)
    kind: Mapped[str] = mapped_column(String(10))
    title: Mapped[str | None] = mapped_column(String(50), default=None)
    created_by: Mapped[int] = mapped_column(BigId, ForeignKey("users.id"))
    last_seq: Mapped[int] = mapped_column(BigInteger, default=0)

    members: Mapped[list["ChatRoomMember"]] = relationship(
        back_populates="room", lazy="selectin", order_by="ChatRoomMember.user_id"
    )


class ChatRoomMember(Base):
    """대화방 멤버 (마이그레이션 014). 읽지 않은 수 = last_seq - last_read_seq."""

    __tablename__ = "chat_room_members"
    __table_args__ = (Index("ix_chat_room_members_user_state", "user_id", "state"),)

    room_id: Mapped[int] = mapped_column(BigId, ForeignKey("chat_rooms.id"), primary_key=True)
    user_id: Mapped[int] = mapped_column(BigId, ForeignKey("users.id"), primary_key=True)
    state: Mapped[str] = mapped_column(String(10))
    last_read_seq: Mapped[int] = mapped_column(BigInteger, default=0)
    joined_at: Mapped[datetime | None] = mapped_column(UtcDateTime, default=None)
    left_at: Mapped[datetime | None] = mapped_column(UtcDateTime, default=None)

    room: Mapped[ChatRoom] = relationship(back_populates="members")
    user: Mapped[User] = relationship(lazy="joined")


class ChatMessage(Base):
    """메시지 (마이그레이션 014). 방 안 순번 seq, 보낸 사람별 client_request_id로 중복 방지."""

    __tablename__ = "chat_messages"
    __table_args__ = (
        UniqueConstraint("room_id", "seq", name="uk_chat_messages_room_seq"),
        UniqueConstraint("sender_id", "client_request_id", name="uk_chat_messages_client_request"),
    )

    id: Mapped[int] = mapped_column(BigId, primary_key=True)
    room_id: Mapped[int] = mapped_column(BigId, ForeignKey("chat_rooms.id"))
    seq: Mapped[int] = mapped_column(BigInteger)
    sender_id: Mapped[int] = mapped_column(BigId, ForeignKey("users.id"))
    client_request_id: Mapped[str] = mapped_column(String(36))
    message_type: Mapped[str] = mapped_column(String(20), default="text")
    body: Mapped[str] = mapped_column(String(1000), default="")
    ref_id: Mapped[int | None] = mapped_column(BigId, default=None)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)

    sender: Mapped[User] = relationship(lazy="joined")
