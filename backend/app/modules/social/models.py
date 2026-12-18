from datetime import datetime

from sqlalchemy import ForeignKey, Index
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, BigId, UtcDateTime, utcnow


class Follow(Base):
    """팔로우 (ERD §3, 마이그레이션 004). 쌍마다 1행."""

    __tablename__ = "follows"
    __table_args__ = (Index("ix_follows_followee_created", "followee_id", "created_at"),)

    follower_id: Mapped[int] = mapped_column(BigId, ForeignKey("users.id"), primary_key=True)
    followee_id: Mapped[int] = mapped_column(BigId, ForeignKey("users.id"), primary_key=True)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)


class Block(Base):
    """차단 (ERD §3, 마이그레이션 004). 한쪽이 차단하면 서로 보이지 않는다."""

    __tablename__ = "blocks"
    __table_args__ = (Index("ix_blocks_blocked", "blocked_id"),)

    blocker_id: Mapped[int] = mapped_column(BigId, ForeignKey("users.id"), primary_key=True)
    blocked_id: Mapped[int] = mapped_column(BigId, ForeignKey("users.id"), primary_key=True)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)
