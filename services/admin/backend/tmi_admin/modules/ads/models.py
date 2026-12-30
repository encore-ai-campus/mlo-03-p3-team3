"""광고 (ERD §8). 표는 schema/install.sql에 이미 있다. 관리 기능(AD01·AD02)과 같이 쓴다."""

from datetime import date, datetime

from sqlalchemy import (
    CHAR,
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    ForeignKey,
    Index,
    Integer,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    select,
)
from sqlalchemy.orm import Mapped, mapped_column

from tmi_admin.db.base import Base, BigId, TimestampMixin, TinyInt, UtcDateTime, utcnow


class Advertiser(TimestampMixin, Base):
    __tablename__ = "advertisers"
    __table_args__ = {"schema": "tmi_ads"}

    id: Mapped[int] = mapped_column(BigId, primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    contact_name: Mapped[str | None] = mapped_column(String(50))
    contact_phone: Mapped[str | None] = mapped_column(String(20))
    # 광고주의 SNS 계정. 이 계정과 차단 관계인 회원에게는 광고를 내보내지 않는다.
    profile_user_id: Mapped[int] = mapped_column(BigId, ForeignKey("users.id"), unique=True)
    status: Mapped[str] = mapped_column(String(20), index=True)
    # 광고주에게 보이는 정지 사유
    suspend_reason: Mapped[str | None] = mapped_column(String(300))
    created_by: Mapped[int] = mapped_column(BigId, ForeignKey("users.id"))


class AdCampaign(TimestampMixin, Base):
    __tablename__ = "ad_campaigns"
    __table_args__ = (
        Index("ix_ad_campaigns_status", "status", "starts_at", "ends_at"),
        {"schema": "tmi_ads"},
    )

    id: Mapped[int] = mapped_column(BigId, primary_key=True)
    advertiser_id: Mapped[int] = mapped_column(
        BigId, ForeignKey("tmi_ads.advertisers.id"), index=True
    )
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
    # draft/pending/approved/rejected
    review_status: Mapped[str] = mapped_column(String(20), default="draft")
    submitted_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
    reviewed_by: Mapped[int | None] = mapped_column(BigId, ForeignKey("users.id"))
    reviewed_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
    review_note: Mapped[str | None] = mapped_column(String(300))
    # 운영팀이 강제로 멈춘 시각. 값이 있으면 광고주가 다시 켤 수 없다.
    suspended_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
    suspended_by: Mapped[int | None] = mapped_column(BigId, ForeignKey("users.id"))
    suspend_reason: Mapped[str | None] = mapped_column(String(300))
    created_by: Mapped[int] = mapped_column(BigId, ForeignKey("users.id"))


class AdGroup(Base):
    __tablename__ = "ad_groups"
    __table_args__ = (
        Index("ix_ad_groups_campaign", "campaign_id", "status"),
        Index("ix_ad_groups_placement", "placement", "status"),
        {"schema": "tmi_ads"},
    )

    id: Mapped[int] = mapped_column(BigId, primary_key=True)
    campaign_id: Mapped[int] = mapped_column(BigId, ForeignKey("tmi_ads.ad_campaigns.id"))
    name: Mapped[str | None] = mapped_column(String(100))
    placement: Mapped[str] = mapped_column(String(20))
    frequency_cap_daily: Mapped[int] = mapped_column(TinyInt, default=3)
    use_interest: Mapped[bool] = mapped_column(Boolean)
    status: Mapped[str] = mapped_column(String(20))
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)


class AdGroupTarget(Base):
    __tablename__ = "ad_group_targets"
    __table_args__ = (
        Index("ix_ad_group_targets_ref", "target_type", "target_ref"),
        {"schema": "tmi_ads"},
    )

    id: Mapped[int] = mapped_column(BigId, primary_key=True)
    ad_group_id: Mapped[int] = mapped_column(BigId, ForeignKey("tmi_ads.ad_groups.id"), index=True)
    target_type: Mapped[str] = mapped_column(String(20))
    target_ref: Mapped[int | None] = mapped_column(BigId)
    target_value: Mapped[str | None] = mapped_column(String(100))


class AdCreative(TimestampMixin, Base):
    __tablename__ = "ad_creatives"
    __table_args__ = (
        Index("ix_ad_creatives_group", "ad_group_id", "review_status"),
        {"schema": "tmi_ads"},
    )

    id: Mapped[int] = mapped_column(BigId, primary_key=True)
    ad_group_id: Mapped[int] = mapped_column(BigId, ForeignKey("tmi_ads.ad_groups.id"))
    name: Mapped[str | None] = mapped_column(String(100))
    headline: Mapped[str] = mapped_column(String(40))
    body: Mapped[str] = mapped_column(String(200))
    media_id: Mapped[int | None] = mapped_column(BigId, ForeignKey("media_assets.id"))
    landing_type: Mapped[str] = mapped_column(String(20))
    landing_post_id: Mapped[int | None] = mapped_column(BigId, ForeignKey("posts.id"))
    # landing_type이 url일 때만. https만 받는다.
    landing_url: Mapped[str | None] = mapped_column(String(500))
    # landing_type이 url일 때 버튼 글자를 고르는 유형: site, shop, recruit, event
    link_type: Mapped[str] = mapped_column(String(20), default="site")
    # 광고주가 켜고 끄는 값
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    review_status: Mapped[str] = mapped_column(String(20), default="pending")
    reviewed_by: Mapped[int | None] = mapped_column(BigId, ForeignKey("users.id"))
    review_note: Mapped[str | None] = mapped_column(String(300))
    reviewed_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
    version: Mapped[int] = mapped_column(Integer, default=1)


class AdDailyDelivery(Base):
    """캠페인의 시간대별 노출 수와 가상 지출. 날짜와 시각은 한국 시간이다."""

    __tablename__ = "ad_daily_delivery"
    __table_args__ = {"schema": "tmi_ads"}

    campaign_id: Mapped[int] = mapped_column(
        BigId, ForeignKey("tmi_ads.ad_campaigns.id"), primary_key=True
    )
    delivery_date: Mapped[date] = mapped_column(Date, primary_key=True)
    hour: Mapped[int] = mapped_column(TinyInt, primary_key=True, autoincrement=False)
    served: Mapped[int] = mapped_column(Integer, default=0)
    spend: Mapped[int] = mapped_column(Integer, default=0)
    updated_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow, onupdate=utcnow)


class AdUserFrequency(Base):
    __tablename__ = "ad_user_frequency"
    __table_args__ = {"schema": "tmi_ads"}

    user_id: Mapped[int] = mapped_column(BigId, ForeignKey("users.id"), primary_key=True)
    campaign_id: Mapped[int] = mapped_column(
        BigId, ForeignKey("tmi_ads.ad_campaigns.id"), primary_key=True
    )
    delivery_date: Mapped[date] = mapped_column(Date, primary_key=True)
    served: Mapped[int] = mapped_column(SmallInteger, default=0)
    # 마지막으로 served를 올린 시각. 30분 안에 다시 실으면 세지 않는다(#224).
    last_counted_at: Mapped[datetime | None] = mapped_column(UtcDateTime)


class AdHiddenCreative(Base):
    __tablename__ = "ad_hidden_creatives"
    __table_args__ = {"schema": "tmi_ads"}

    user_id: Mapped[int] = mapped_column(BigId, ForeignKey("users.id"), primary_key=True)
    creative_id: Mapped[int] = mapped_column(
        BigId, ForeignKey("tmi_ads.ad_creatives.id"), primary_key=True
    )
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)


class AdClick(Base):
    """CPC 광고를 누른 기록. 백엔드가 여러 대여도 노출 하나에 비용을 한 번만 뺀다."""

    __tablename__ = "ad_clicks"
    __table_args__ = (
        Index("ix_ad_clicks_user", "user_id", "creative_id", "clicked_at"),
        {"schema": "tmi_ads"},
    )

    impression_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    campaign_id: Mapped[int] = mapped_column(BigId, ForeignKey("tmi_ads.ad_campaigns.id"))
    creative_id: Mapped[int] = mapped_column(BigId, ForeignKey("tmi_ads.ad_creatives.id"))
    user_id: Mapped[int | None] = mapped_column(BigId, ForeignKey("users.id"))
    charged: Mapped[int] = mapped_column(Integer)
    clicked_at: Mapped[datetime] = mapped_column(UtcDateTime)


class AdInterest(Base):
    """광고주가 고르는 관심사. 민감정보 관심사는 넣지 않는다."""

    __tablename__ = "ad_interests"
    __table_args__ = {"schema": "tmi_ads"}

    code: Mapped[str] = mapped_column(String(40), primary_key=True)
    name: Mapped[str] = mapped_column(String(50))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)


class AdInterestHashtag(Base):
    __tablename__ = "ad_interest_hashtags"
    __table_args__ = {"schema": "tmi_ads"}

    interest_code: Mapped[str] = mapped_column(
        String(40), ForeignKey("tmi_ads.ad_interests.code"), primary_key=True
    )
    hashtag_id: Mapped[int] = mapped_column(
        BigId, ForeignKey("hashtags.id"), primary_key=True, index=True
    )


class AdAccount(Base):
    """광고주의 가상 잔액. 원장 합계와 같아야 한다."""

    __tablename__ = "ad_accounts"
    __table_args__ = (CheckConstraint("balance >= 0"), {"schema": "tmi_ads"})

    advertiser_id: Mapped[int] = mapped_column(
        BigId, ForeignKey("tmi_ads.advertisers.id"), primary_key=True, autoincrement=False
    )
    balance: Mapped[int] = mapped_column(BigInteger, default=0)
    updated_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow, onupdate=utcnow)


class AdTransaction(Base):
    """가상 광고비 원장. 추가만 한다."""

    __tablename__ = "ad_transactions"
    __table_args__ = (
        UniqueConstraint("advertiser_id", "idempotency_key"),
        Index("ix_ad_transactions_advertiser", "advertiser_id", "created_at"),
        Index("ix_ad_transactions_campaign", "campaign_id", "created_at"),
        {"schema": "tmi_ads"},
    )

    id: Mapped[int] = mapped_column(BigId, primary_key=True)
    advertiser_id: Mapped[int] = mapped_column(BigId, ForeignKey("tmi_ads.advertisers.id"))
    # virtual_credit(+), click_charge(-), click_reversal(+)
    type: Mapped[str] = mapped_column(String(20))
    amount: Mapped[int] = mapped_column(BigInteger)
    balance_after: Mapped[int] = mapped_column(BigInteger)
    campaign_id: Mapped[int | None] = mapped_column(BigId, ForeignKey("tmi_ads.ad_campaigns.id"))
    creative_id: Mapped[int | None] = mapped_column(BigId, ForeignKey("tmi_ads.ad_creatives.id"))
    impression_id: Mapped[str | None] = mapped_column(CHAR(36), unique=True)
    reverses_id: Mapped[int | None] = mapped_column(
        BigId, ForeignKey("tmi_ads.ad_transactions.id"), unique=True
    )
    idempotency_key: Mapped[str | None] = mapped_column(String(64))
    reason: Mapped[str | None] = mapped_column(String(500))
    created_by: Mapped[int | None] = mapped_column(BigId, ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)


class AdPolicy(Base):
    """클릭 단가와 심사 기준. 바꿀 때는 새 행을 더하고 적용 시각이 지난 최신 행을 쓴다."""

    __tablename__ = "ad_policies"
    __table_args__ = {"schema": "tmi_ads"}

    id: Mapped[int] = mapped_column(BigId, primary_key=True)
    cpc_amount: Mapped[int] = mapped_column(Integer)
    review_guide: Mapped[str] = mapped_column(Text)
    effective_from: Mapped[datetime] = mapped_column(UtcDateTime, unique=True)
    created_by: Mapped[int | None] = mapped_column(BigId, ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)


# 심사할 소재. 광고주가 먼저 끝낸 광고는 뺀다.
WAITING_REVIEW = (AdCreative.review_status == "pending") & AdCreative.ad_group_id.in_(
    select(AdGroup.id)
    .join(AdCampaign, AdCampaign.id == AdGroup.campaign_id)
    .where(AdCampaign.status != "ended")
)
WAITING_CAMPAIGN = (AdCampaign.review_status == "pending") & (AdCampaign.status != "ended")
