from datetime import datetime

from sqlalchemy import ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, BigId, TimestampMixin, UtcDateTime
from app.modules.accounts.models import User

# 기존 테스트·코드가 posts.models에서 Base를 가져오던 경로를 유지한다.
__all__ = ["Base", "Post"]


class Post(TimestampMixin, Base):
    """게시물 (ERD §4, 마이그레이션 001·003).

    author_id는 기존 글 보완(011)이 끝날 때까지 NULL을 허용한다. NOT NULL·FK는 012에서 건다.
    """

    __tablename__ = "posts"
    __table_args__ = (
        Index("ix_posts_status_created", "status", "created_at", "id"),
        Index("ix_posts_author_created", "author_id", "created_at", "id"),
    )

    id: Mapped[int] = mapped_column(BigId, primary_key=True)
    author_id: Mapped[int | None] = mapped_column(BigId, ForeignKey("users.id"), default=None)
    title: Mapped[str] = mapped_column(String(100))
    content: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), default="active")
    version: Mapped[int] = mapped_column(Integer, default=1)
    like_count: Mapped[int] = mapped_column(Integer, default=0)
    comment_count: Mapped[int] = mapped_column(Integer, default=0)
    deleted_at: Mapped[datetime | None] = mapped_column(UtcDateTime, default=None)

    author: Mapped[User | None] = relationship(lazy="joined")
