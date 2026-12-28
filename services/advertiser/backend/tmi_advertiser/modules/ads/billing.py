"""가상 잔액과 과금 내역. 광고주는 조회만 한다."""

from datetime import date, datetime, time
from typing import Annotated, Literal

from fastapi import APIRouter, Query
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from tmi_advertiser.common.deps import Db
from tmi_advertiser.common.schemas import UtcTimestamp
from tmi_advertiser.db.base import utcnow
from tmi_advertiser.modules.ads.access import CurrentAdvertiser
from tmi_advertiser.modules.ads.models import AdCampaign, AdTransaction
from tmi_advertiser.modules.ads.states import KST, balance_of

router = APIRouter(prefix="/api/advertiser/billing", tags=["advertiser"])

Page = Annotated[int, Query(ge=1, le=100_000)]
Size = Annotated[int, Query(ge=1, le=100)]
Kind = Literal["VIRTUAL_CREDIT", "CLICK_CHARGE", "CLICK_REVERSAL"]
SPEND = ("click_charge", "click_reversal")


class BillingSummary(BaseModel):
    currency: Literal["KRW"] = "KRW"
    is_simulated: Literal[True] = True
    balance: int
    total_spend: int
    # 끝나지 않은 캠페인의 총예산 합
    campaign_budget: int
    as_of: UtcTimestamp


class Transaction(BaseModel):
    transaction_id: int
    type: Kind
    amount: int
    balance_after: int
    campaign_id: int | None
    campaign_name: str | None
    creative_id: int | None
    created_at: UtcTimestamp


class TransactionPage(BaseModel):
    items: list[Transaction]
    page: int
    size: int
    total: int


def kst_start(day: date) -> datetime:
    """한국 시간 그날 0시의 UTC 시각."""
    return datetime.combine(day, time.min) - KST


def spent(db: Session, advertiser_id: int, *conditions) -> int:
    """과금에서 취소를 뺀 금액."""
    total = db.scalar(
        select(func.sum(AdTransaction.amount)).where(
            AdTransaction.advertiser_id == advertiser_id,
            AdTransaction.type.in_(SPEND),
            *conditions,
        )
    )
    return -int(total or 0)


@router.get("/summary", response_model=BillingSummary)
def summary(advertiser: CurrentAdvertiser, db: Db) -> BillingSummary:
    now = utcnow()
    budget = db.scalar(
        select(func.sum(AdCampaign.total_budget)).where(
            AdCampaign.advertiser_id == advertiser.id,
            AdCampaign.status != "ended",
            AdCampaign.ends_at > now,
        )
    )
    return BillingSummary(
        balance=balance_of(db, advertiser.id),
        total_spend=spent(db, advertiser.id),
        campaign_budget=int(budget or 0),
        as_of=now,
    )


@router.get("/transactions", response_model=TransactionPage)
def transactions(
    advertiser: CurrentAdvertiser,
    db: Db,
    first: Annotated[date | None, Query(alias="from")] = None,
    to: date | None = None,
    type: Kind | None = None,
    campaign_id: Annotated[int | None, Query(gt=0)] = None,
    page: Page = 1,
    size: Size = 20,
) -> TransactionPage:
    """한국 시간 날짜로 from부터 to 전날까지. 누른 회원과 운영자 정보는 보내지 않는다."""
    stmt = select(AdTransaction).where(AdTransaction.advertiser_id == advertiser.id)
    if first:
        stmt = stmt.where(AdTransaction.created_at >= kst_start(first))
    if to:
        stmt = stmt.where(AdTransaction.created_at < kst_start(to))
    if type:
        stmt = stmt.where(AdTransaction.type == type.lower())
    if campaign_id:
        stmt = stmt.where(AdTransaction.campaign_id == campaign_id)
    total = db.scalar(select(func.count()).select_from(stmt.subquery()))
    rows = db.scalars(
        stmt.order_by(AdTransaction.id.desc()).offset((page - 1) * size).limit(size)
    ).all()
    names = dict(
        db.execute(
            select(AdCampaign.id, AdCampaign.name).where(
                AdCampaign.id.in_({row.campaign_id for row in rows if row.campaign_id})
            )
        ).all()
    )
    return TransactionPage(
        items=[
            Transaction(
                transaction_id=row.id,
                type=row.type.upper(),
                amount=row.amount,
                balance_after=row.balance_after,
                campaign_id=row.campaign_id,
                campaign_name=names.get(row.campaign_id),
                creative_id=row.creative_id,
                created_at=row.created_at,
            )
            for row in rows
        ],
        page=page,
        size=size,
        total=total,
    )
