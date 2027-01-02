from datetime import datetime

from sqlalchemy import CHAR, ForeignKey, Index, Integer, SmallInteger, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from tmi_sns.db.base import Base, BigId, TimestampMixin, TinyInt, UtcDateTime, utcnow
from tmi_sns.modules.accounts.models import User

# 기존 테스트·코드가 posts.models에서 Base를 가져오던 경로를 유지한다.
__all__ = [
    "Base",
    "Bookmark",
    "Comment",
    "Hashtag",
    "MediaAsset",
    "Post",
    "PostHashtag",
    "PostLike",
]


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

    @property
    def takes_reactions(self) -> bool:
        """좋아요·댓글을 받는 글. ad는 광고의 반응을 모으는 글이다(modules/ads/ad_posts.py)."""
        return self.status in ("active", "ad")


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


class Comment(TimestampMixin, Base):
    """댓글 (ERD §4)."""

    __tablename__ = "comments"
    __table_args__ = (
        Index("ix_comments_post_status_created", "post_id", "status", "created_at", "id"),
        Index("ix_comments_author_created", "author_id", "created_at"),
        Index("ix_comments_parent_created", "parent_id", "created_at", "id"),
    )

    id: Mapped[int] = mapped_column(BigId, primary_key=True)
    post_id: Mapped[int] = mapped_column(BigId, ForeignKey("posts.id"))
    author_id: Mapped[int] = mapped_column(BigId, ForeignKey("users.id"))
    content: Mapped[str] = mapped_column(String(500))
    status: Mapped[str] = mapped_column(String(20), default="active")
    version: Mapped[int] = mapped_column(Integer, default=1)
    deleted_at: Mapped[datetime | None] = mapped_column(UtcDateTime, default=None)
    # None이면 원댓글. 답글에 단 답글도 같은 원댓글을 가리켜 한 단계만 유지한다.
    parent_id: Mapped[int | None] = mapped_column(BigId, ForeignKey("comments.id"), default=None)

    author: Mapped[User] = relationship(lazy="joined")


class PostLike(Base):
    """좋아요 (ERD §4). 복합 PK라 회원당 글 하나에 1행뿐이다."""

    __tablename__ = "post_likes"
    __table_args__ = (Index("ix_post_likes_user_created", "user_id", "created_at"),)

    post_id: Mapped[int] = mapped_column(BigId, ForeignKey("posts.id"), primary_key=True)
    user_id: Mapped[int] = mapped_column(BigId, ForeignKey("users.id"), primary_key=True)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)


class Bookmark(Base):
    """북마크 (schema/install.sql, BE-BMK-01). 본인만 본다."""

    __tablename__ = "bookmarks"
    __table_args__ = (Index("ix_bookmarks_user_created", "user_id", "created_at"),)

    user_id: Mapped[int] = mapped_column(BigId, ForeignKey("users.id"), primary_key=True)
    post_id: Mapped[int] = mapped_column(BigId, ForeignKey("posts.id"), primary_key=True)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)


class Repost(Base):
    """리포스트 (034_create_reposts.sql, #729). 회원당 글 하나에 1행뿐이다."""

    __tablename__ = "reposts"
    __table_args__ = (
        Index("idx_reposts_user_created", "user_id", "created_at"),
        Index("idx_reposts_post_id", "post_id"),
    )

    user_id: Mapped[int] = mapped_column(BigId, ForeignKey("users.id"), primary_key=True)
    post_id: Mapped[int] = mapped_column(BigId, ForeignKey("posts.id"), primary_key=True)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)


class HiddenPost(Base):
    """관심 없음을 누른 글 (026_hidden_posts.sql). 그 회원의 추천에서만 뺀다."""

    __tablename__ = "hidden_posts"

    user_id: Mapped[int] = mapped_column(BigId, ForeignKey("users.id"), primary_key=True)
    post_id: Mapped[int] = mapped_column(BigId, ForeignKey("posts.id"), primary_key=True)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)


class Hashtag(Base):
    """해시태그 사전 (ERD §4). name은 정규화한 소문자."""

    __tablename__ = "hashtags"

    id: Mapped[int] = mapped_column(BigId, primary_key=True)
    name: Mapped[str] = mapped_column(String(50), unique=True)
    display_name: Mapped[str] = mapped_column(String(50))
    review_status: Mapped[str] = mapped_column(String(20), default="pending")
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)


class PostHashtag(Base):
    __tablename__ = "post_hashtags"
    __table_args__ = (Index("ix_post_hashtags_hashtag_post", "hashtag_id", "post_id"),)

    post_id: Mapped[int] = mapped_column(BigId, ForeignKey("posts.id"), primary_key=True)
    hashtag_id: Mapped[int] = mapped_column(BigId, ForeignKey("hashtags.id"), primary_key=True)
    position: Mapped[int] = mapped_column(TinyInt, default=0)
