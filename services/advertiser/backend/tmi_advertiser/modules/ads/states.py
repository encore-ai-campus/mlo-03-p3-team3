"""광고 상태 계산과 캠페인 목록 응답. 송출 상태는 시간과 잔액에 따라 바뀌어 저장하지 않는다."""

from datetime import date, timedelta
from typing import Literal

from pydantic import BaseModel
from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from tmi_advertiser.common.schemas import UtcTimestamp
from tmi_advertiser.db.base import utcnow
from tmi_advertiser.modules.ads.models import (
    AdAccount,
    AdCampaign,
    AdCreative,
    AdDailyDelivery,
    AdGroup,
    Advertiser,
)
from tmi_advertiser.modules.media import storage
from tmi_advertiser.modules.posts.models import MediaAsset

KST = timedelta(hours=9)

Review = Literal["DRAFT", "PENDING", "APPROVED", "REJECTED"]
Delivery = Literal["NOT_STARTED", "ACTIVE", "PAUSED", "SUSPENDED", "EXHAUSTED", "ENDED"]
State = Literal[
    "preparing",
    "in_review",
    "rejected",
    "ready",
    "active",
    "exhausted",
    "paused",
    "suspended",
    "ended",
]


class CampaignSummary(BaseModel):
    id: int
    campaign_id: int
    name: str
    status: str
    review_status: Review
    delivery_status: Delivery
    # 심사·송출 상태와 소재 심사를 합친 화면용 상태
    state: State
    review_note: str | None
    image_url: str | None
    starts_at: UtcTimestamp
    ends_at: UtcTimestamp
    total_budget: int
    daily_budget: int
    spend: int
    served: int


def today() -> date:
    return (utcnow() + KST).date()


def balance_of(db: Session, advertiser_id: int) -> int:
    return db.scalar(select(AdAccount.balance).where(AdAccount.advertiser_id == advertiser_id)) or 0


def usage(db: Session, ids: list[int]) -> dict[int, tuple[int, int, int]]:
    """캠페인별 (내보낸 횟수, 쓴 금액, 오늘 쓴 금액)."""
    row = AdDailyDelivery
    return {
        campaign_id: (int(served), int(total), int(day))
        for campaign_id, served, total, day in db.execute(
            select(
                row.campaign_id,
                func.sum(row.served),
                func.sum(row.spend),
                func.sum(case((row.delivery_date == today(), row.spend), else_=0)),
            )
            .where(row.campaign_id.in_(ids))
            .group_by(row.campaign_id)
        )
    }


def delivery_status(row: AdCampaign, active: bool, total: int, day: int, balance: int) -> Delivery:
    now = utcnow()
    if row.status == "ended" or (row.review_status == "approved" and row.ends_at <= now):
        return "ENDED"
    if row.suspended_at is not None or not active:
        return "SUSPENDED"
    if row.status == "paused":
        return "PAUSED"
    if row.review_status != "approved" or row.starts_at > now:
        return "NOT_STARTED"
    left = min(row.total_budget - total, row.daily_budget - day)
    if row.bid_type == "cpc":
        exhausted = min(left, balance) < row.bid_amount
    else:
        exhausted = left <= 0
    return "EXHAUSTED" if exhausted else "ACTIVE"


def _state(row: AdCampaign, delivery: Delivery, creatives: set[str]) -> State:
    if delivery == "ENDED":
        return "ended"
    if delivery == "SUSPENDED":
        return "suspended"
    if row.review_status == "pending":
        return "in_review"
    if row.review_status == "rejected":
        return "rejected"
    if row.review_status == "draft":
        return "preparing"
    if "approved" not in creatives:
        # 캠페인은 승인됐지만 나갈 소재가 없다.
        for status, state in (
            ("pending", "in_review"),
            ("suspended", "suspended"),
            ("rejected", "rejected"),
        ):
            if status in creatives:
                return state
        return "preparing"
    return {
        "PAUSED": "paused",
        "NOT_STARTED": "ready",
        "EXHAUSTED": "exhausted",
        "ACTIVE": "active",
    }[delivery]


def _note(row: AdCampaign, state: State, creatives: list[AdCreative]) -> str | None:
    if state not in ("rejected", "suspended"):
        return None
    if row.suspended_at is not None:
        return row.suspend_reason
    if row.review_status == "rejected" and row.review_note:
        return row.review_note
    wanted = "suspended" if state == "suspended" else "rejected"
    return next((c.review_note for c in creatives if c.review_status == wanted), None)


def present(db: Session, advertiser: Advertiser, rows: list[AdCampaign]) -> list[CampaignSummary]:
    ids = [row.id for row in rows]
    creatives: dict[int, list[tuple[AdCreative, str | None]]] = {row_id: [] for row_id in ids}
    for campaign_id, creative, image_key in db.execute(
        select(AdGroup.campaign_id, AdCreative, MediaAsset.storage_key)
        .join(AdGroup, AdGroup.id == AdCreative.ad_group_id)
        .outerjoin(
            MediaAsset, (MediaAsset.id == AdCreative.media_id) & (MediaAsset.status != "deleted")
        )
        .where(AdGroup.campaign_id.in_(ids))
        .order_by(AdCreative.id)
    ):
        creatives[campaign_id].append((creative, image_key))
    used = usage(db, ids)
    balance = balance_of(db, advertiser.id)
    items = []
    for row in rows:
        mine = [creative for creative, _ in creatives[row.id]]
        served, total, day = used.get(row.id, (0, 0, 0))
        delivery = delivery_status(row, advertiser.status == "active", total, day, balance)
        state = _state(row, delivery, {creative.review_status for creative in mine})
        items.append(
            CampaignSummary(
                id=row.id,
                campaign_id=row.id,
                name=row.name,
                status=row.status,
                review_status=row.review_status.upper(),
                delivery_status=delivery,
                state=state,
                review_note=_note(row, state, mine),
                image_url=image_url(next((key for _, key in creatives[row.id] if key), None)),
                starts_at=row.starts_at,
                ends_at=row.ends_at,
                total_budget=row.total_budget,
                daily_budget=row.daily_budget,
                spend=total,
                served=served,
            )
        )
    return items


def image_url(key: str | None) -> str | None:
    return storage.url_for(storage.image_preview_key(key)) if key else None
