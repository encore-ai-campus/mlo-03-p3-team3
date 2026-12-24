from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import CHAR, Boolean, CheckConstraint, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from tmi_sns.db.base import Base, BigId, TimestampMixin, UtcDateTime, utcnow

if TYPE_CHECKING:
    from tmi_sns.modules.posts.models import MediaAsset


class User(TimestampMixin, Base):
    """회원 (ERD §3). email·password_hash는 본인 외에 내보내지 않는다."""

    __tablename__ = "users"

    id: Mapped[int] = mapped_column(BigId, primary_key=True)
    email: Mapped[str] = mapped_column(String(255), unique=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    handle: Mapped[str] = mapped_column(String(20), unique=True)
    role: Mapped[str] = mapped_column(String(20), default="member")
    status: Mapped[str] = mapped_column(String(20), default="active")
    personalized_ads: Mapped[bool] = mapped_column(Boolean, default=True)
    suspended_until: Mapped[datetime | None] = mapped_column(UtcDateTime, default=None)
    last_active_at: Mapped[datetime | None] = mapped_column(UtcDateTime, default=None)
    withdrawn_at: Mapped[datetime | None] = mapped_column(UtcDateTime, default=None)

    profile: Mapped["Profile"] = relationship(back_populates="user", lazy="joined")

    def is_suspended(self, now: datetime) -> bool:
        """정지 기간이 지나면 별도 작업 없이 활성으로 본다(BE-ACC-07)."""
        if self.status != "suspended":
            return False
        return self.suspended_until is None or self.suspended_until > now


class Profile(Base):
    __tablename__ = "profiles"

    user_id: Mapped[int] = mapped_column(BigId, ForeignKey("users.id"), primary_key=True)
    nickname: Mapped[str] = mapped_column(String(30))
    bio: Mapped[str] = mapped_column(String(160), default="")
    avatar_media_id: Mapped[int | None] = mapped_column(BigId, ForeignKey("media_assets.id"))
    updated_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow, onupdate=utcnow)

    user: Mapped[User] = relationship(back_populates="profile")
    avatar_media: Mapped["MediaAsset | None"] = relationship(
        "MediaAsset", lazy="joined", viewonly=True
    )


class BusinessProfile(TimestampMixin, Base):
    """광고용 계정 정보. 회원당 한 줄이고, 없거나 status가 off면 개인 계정이다."""

    __tablename__ = "business_profiles"
    __table_args__ = (
        CheckConstraint("type IN ('business','creator')", name="ck_business_profiles_1"),
        CheckConstraint("status IN ('active','off')", name="ck_business_profiles_2"),
    )

    user_id: Mapped[int] = mapped_column(BigId, ForeignKey("users.id"), primary_key=True)
    type: Mapped[str] = mapped_column(String(20))
    category: Mapped[str] = mapped_column(String(20))
    show_category: Mapped[bool] = mapped_column(Boolean, default=True)
    # 로그인 이메일(users.email)과 별개다. 대신 쓰거나 미리 채우지 않는다.
    public_email: Mapped[str | None] = mapped_column(String(255))
    public_phone: Mapped[str | None] = mapped_column(String(20))
    website: Mapped[str | None] = mapped_column(String(255))
    show_contact: Mapped[bool] = mapped_column(Boolean, default=False)
    status: Mapped[str] = mapped_column(String(20), default="active")


class UserSession(Base):
    __tablename__ = "user_sessions"

    id: Mapped[int] = mapped_column(BigId, primary_key=True)
    user_id: Mapped[int] = mapped_column(BigId, ForeignKey("users.id"), index=True)
    token_hash: Mapped[str] = mapped_column(CHAR(64), unique=True)
    expires_at: Mapped[datetime] = mapped_column(UtcDateTime)
    revoked_at: Mapped[datetime | None] = mapped_column(UtcDateTime, default=None)
    last_seen_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)


class TermsAgreement(Base):
    __tablename__ = "terms_agreements"

    id: Mapped[int] = mapped_column(BigId, primary_key=True)
    user_id: Mapped[int] = mapped_column(BigId, ForeignKey("users.id"), index=True)
    terms_type: Mapped[str] = mapped_column(String(20))
    terms_version: Mapped[str] = mapped_column(String(20))
    agreed_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)
