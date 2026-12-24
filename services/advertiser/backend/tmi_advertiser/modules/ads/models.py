"""광고 (ERD §8). 표는 schema/install.sql에 이미 있다. 관리 기능(AD01·AD02)과 같이 쓴다."""

from datetime import datetime

from sqlalchemy import ForeignKey, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from tmi_advertiser.db.base import Base, BigId, TimestampMixin, UtcDateTime


class Advertiser(TimestampMixin, Base):
    __tablename__ = "advertisers"

    id: Mapped[int] = mapped_column(BigId, primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    # 광고주의 SNS 계정. 이 계정과 차단 관계인 회원에게는 광고를 내보내지 않는다.
    profile_user_id: Mapped[int] = mapped_column(BigId, ForeignKey("users.id"), unique=True)
    status: Mapped[str] = mapped_column(String(20), index=True)
    created_by: Mapped[int] = mapped_column(BigId, ForeignKey("users.id"))


class AdCampaign(TimestampMixin, Base):
    __tablename__ = "ad_campaigns"
    __table_args__ = (Index("ix_ad_campaigns_status", "status", "starts_at", "ends_at"),)

    id: Mapped[int] = mapped_column(BigId, primary_key=True)
    advertiser_id: Mapped[int] = mapped_column(BigId, ForeignKey("advertisers.id"), index=True)
    name: Mapped[str] = mapped_column(String(100))
    objective: Mapped[str] = mapped_column(String(20))
    bid_type: Mapped[str] = mapped_column(String(20))
    # 가상 포인트. CPM이면 1,000회당 값이다.
    bid_amount: Mapped[int] = mapped_column(Integer)
    daily_budget: Mapped[int] = mapped_column(Integer)
    total_budget: Mapped[int] = mapped_column(Integer)
    starts_at: Mapped[datetime] = mapped_column(UtcDateTime)
    ends_at: Mapped[datetime] = mapped_column(UtcDateTime)
    status: Mapped[str] = mapped_column(String(20))
    created_by: Mapped[int] = mapped_column(BigId, ForeignKey("users.id"))
