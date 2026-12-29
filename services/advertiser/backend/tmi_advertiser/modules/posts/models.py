from datetime import datetime

from sqlalchemy import CHAR, ForeignKey, Index, Integer, SmallInteger, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from tmi_advertiser.db.base import Base, BigId, TimestampMixin, TinyInt, UtcDateTime, utcnow
from tmi_advertiser.modules.accounts.models import User


class Post(TimestampMixin, Base):
    """게시물 (ERD §4)."""

    __tablename__ = "posts"
    __table_args__ = (
        Index("ix_posts_status_created", "status", "created_at", "id"),
        Index("ix_posts_author_created", "author_id", "created_at", "id"),
    )

    id: Mapped[int] = mapped_column(BigId, primary_key=True)
    author_id: Mapped[int] = mapped_column(BigId, ForeignKey("users.id"))
    title: Mapped[str] = mapped_column(String(100))
    content: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), default="active")
    version: Mapped[int] = mapped_column(Integer, default=1)
    like_count: Mapped[int] = mapped_column(Integer, default=0)
    comment_count: Mapped[int] = mapped_column(Integer, default=0)
    deleted_at: Mapped[datetime | None] = mapped_column(UtcDateTime, default=None)
    # 사진 없는 글의 카드 배경. "#rrggbb" 소문자, None이면 화면의 기본색
    background_color: Mapped[str | None] = mapped_column(CHAR(7), default=None)

    author: Mapped[User] = relationship(lazy="joined")


class MediaAsset(Base):
    __tablename__ = "media_assets"

    id: Mapped[int] = mapped_column(BigId, primary_key=True)
    owner_id: Mapped[int] = mapped_column(BigId, ForeignKey("users.id"))
    post_id: Mapped[int | None] = mapped_column(BigId, ForeignKey("posts.id"))
    kind: Mapped[str] = mapped_column(String(20))
    storage_key: Mapped[str] = mapped_column(String(255), unique=True)
    mime_type: Mapped[str] = mapped_column(String(50))
    byte_size: Mapped[int] = mapped_column(Integer)
    width: Mapped[int] = mapped_column(SmallInteger)
    height: Mapped[int] = mapped_column(SmallInteger)
    duration_ms: Mapped[int | None] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(20))
    sort_order: Mapped[int] = mapped_column(TinyInt, default=0)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)
