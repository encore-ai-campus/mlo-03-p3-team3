from datetime import datetime

from sqlalchemy import BigInteger, CheckConstraint, ForeignKey, Index, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from tmi_sns.db.base import Base, BigId, UtcDateTime, utcnow
from tmi_sns.modules.accounts.models import User


class ChatRoom(Base):
    """대화방 (ERD §5, schema/install.sql). 최근 대화 순서는 마지막 메시지 시각으로 정한다."""

    __tablename__ = "chat_rooms"
    __table_args__ = (Index("ix_chat_rooms_created_by", "created_by"),)

    id: Mapped[int] = mapped_column(BigId, primary_key=True)
    kind: Mapped[str] = mapped_column(String(20))
    title: Mapped[str | None] = mapped_column(String(50), default=None)
    created_by: Mapped[int] = mapped_column(BigId, ForeignKey("users.id"))
    last_seq: Mapped[int] = mapped_column(BigInteger, default=0)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)

    members: Mapped[list["ChatRoomMember"]] = relationship(
        back_populates="room", lazy="selectin", order_by="ChatRoomMember.user_id"
    )


class ChatRoomMember(Base):
    """대화방 멤버 (schema/install.sql). 읽지 않은 수 = last_seq - last_read_seq."""

    __tablename__ = "chat_room_members"
    __table_args__ = (Index("ix_chat_room_members_user_state", "user_id", "state"),)

    room_id: Mapped[int] = mapped_column(BigId, ForeignKey("chat_rooms.id"), primary_key=True)
    user_id: Mapped[int] = mapped_column(BigId, ForeignKey("users.id"), primary_key=True)
    state: Mapped[str] = mapped_column(String(20))
    last_read_seq: Mapped[int] = mapped_column(BigInteger, default=0)
    joined_at: Mapped[datetime | None] = mapped_column(UtcDateTime, default=None)
    left_at: Mapped[datetime | None] = mapped_column(UtcDateTime, default=None)

    room: Mapped[ChatRoom] = relationship(back_populates="members")
    user: Mapped[User] = relationship(lazy="joined")


class ChatMessage(Base):
    """메시지 (schema/install.sql). 방 안 순번 seq, 보낸 사람별 client_request_id로 중복 방지."""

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
    body: Mapped[str | None] = mapped_column(String(1000), default=None)
    ref_id: Mapped[int | None] = mapped_column(BigId, default=None)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)
    # 같은 방의 메시지만 가리킨다. 원본은 전송을 취소해도 행이 남으므로 끊기지 않는다.
    reply_to_id: Mapped[int | None] = mapped_column(
        BigId, ForeignKey("chat_messages.id"), default=None, index=True
    )

    sender: Mapped[User] = relationship(lazy="joined")
    # 목록을 읽을 때 원본도 한 번에 가져온다. 원본의 원본까지는 읽지 않는다.
    reply_to: Mapped["ChatMessage | None"] = relationship(
        remote_side=[id], lazy="selectin", join_depth=1
    )


class ChatMessageReaction(Base):
    __tablename__ = "chat_message_reactions"
    __table_args__ = (
        CheckConstraint(
            "reaction IN ('heart', 'like', 'laugh', 'wow', 'sad', 'angry', 'question')",
            name="ck_chat_message_reactions_reaction",
        ),
        Index("idx_chat_message_reactions_user_id", "user_id"),
    )

    message_id: Mapped[int] = mapped_column(BigId, ForeignKey("chat_messages.id"), primary_key=True)
    user_id: Mapped[int] = mapped_column(BigId, ForeignKey("users.id"), primary_key=True)
    reaction: Mapped[str] = mapped_column(String(12))
