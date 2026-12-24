from datetime import datetime

from sqlalchemy import ForeignKey, Index, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from tmi_sns.db.base import Base, BigId, UtcDateTime, utcnow
from tmi_sns.modules.accounts.models import User


class Notification(Base):
    """알림 (ERD §5, schema/install.sql). 같은 group_key는 1행으로 묶고 group_count를 올린다."""

    __tablename__ = "notifications"
    __table_args__ = (
        UniqueConstraint("recipient_id", "group_key", name="uk_notifications_group"),
        Index("ix_notifications_recipient_read", "recipient_id", "read_at", "created_at"),
    )

    id: Mapped[int] = mapped_column(BigId, primary_key=True)
    recipient_id: Mapped[int] = mapped_column(BigId, ForeignKey("users.id"))
    actor_id: Mapped[int | None] = mapped_column(BigId, ForeignKey("users.id"), default=None)
    type: Mapped[str] = mapped_column(String(20))
    target_type: Mapped[str] = mapped_column(String(20))
    target_id: Mapped[int] = mapped_column(BigId)
    group_key: Mapped[str] = mapped_column(String(191))
    group_count: Mapped[int] = mapped_column(Integer, default=1)
    read_at: Mapped[datetime | None] = mapped_column(UtcDateTime, default=None)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)

    actor: Mapped[User | None] = relationship(foreign_keys=[actor_id], lazy="joined")


class NotificationSetting(Base):
    """알림 설정 (schema/install.sql). 행이 없으면 켜짐으로 본다."""

    __tablename__ = "notification_settings"

    user_id: Mapped[int] = mapped_column(BigId, ForeignKey("users.id"), primary_key=True)
    type: Mapped[str] = mapped_column(String(20), primary_key=True)
    enabled: Mapped[bool] = mapped_column(default=True)
