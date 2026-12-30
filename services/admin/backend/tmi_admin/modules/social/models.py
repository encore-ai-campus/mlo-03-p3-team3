from datetime import datetime

from sqlalchemy import ForeignKey, Index
from sqlalchemy.orm import Mapped, mapped_column

from tmi_admin.db.base import Base, BigId, UtcDateTime, utcnow


class Follow(Base):
    """팔로우 (ERD §3). 쌍마다 1행."""

    __tablename__ = "follows"
    __table_args__ = (Index("ix_follows_followee_created", "followee_id", "created_at"),)

    follower_id: Mapped[int] = mapped_column(BigId, ForeignKey("users.id"), primary_key=True)
    followee_id: Mapped[int] = mapped_column(BigId, ForeignKey("users.id"), primary_key=True)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)
