"""가상 광고비 관제: 전체 현황, 원장, 크레딧 지급과 과금 취소 (P0, #221)."""

import csv
from collections import Counter
from datetime import date, datetime, time, timedelta
from io import StringIO
from typing import Literal

from fastapi.responses import StreamingResponse
from sqlalchemy import case, func, select, update
from sqlalchemy.orm import Session, aliased

from tmi_admin.core.errors import AppError, not_found
from tmi_admin.db.base import utcnow
from tmi_admin.modules.accounts.models import User
from tmi_admin.modules.admin.actions.service import audit
from tmi_admin.modules.admin.service import timestamp
from tmi_admin.modules.ads.admin.schemas import Credit, Reversal
from tmi_admin.modules.ads.admin.service import KST, delivery_status
from tmi_admin.modules.ads.models import (
    WAITING_CAMPAIGN,
    WAITING_REVIEW,
    AdAccount,
    AdCampaign,
    AdCreative,
    AdDailyDelivery,
    AdTransaction,
    Advertiser,
)

Kind = Literal["VIRTUAL_CREDIT", "CLICK_CHARGE", "CLICK_REVERSAL"]


def _kst_start(day: date) -> datetime:
    """한국 시간 그날 0시의 UTC 시각."""
    return datetime.combine(day, time.min) - KST


def _sums(db: Session, *conditions) -> dict[str, int]:
    return {
        kind: int(amount)
        for kind, amount in db.execute(
            select(AdTransaction.type, func.sum(AdTransaction.amount))
            .where(*conditions)
            .group_by(AdTransaction.type)
        )
    }


def summary(db: Session) -> dict:
    found = _sums(db)
    tx = AdTransaction
    counts = dict(db.execute(select(tx.type, func.count()).group_by(tx.type)).all())
    ledger = (
        select(tx.advertiser_id, func.sum(tx.amount).label("net"))
        .group_by(tx.advertiser_id)
        .subquery()
    )
    # 광고주별로 대조해야 서로 반대 방향의 차액도 드러난다.
    actual = func.coalesce(AdAccount.balance, 0)
    gap = actual - func.coalesce(ledger.c.net, 0)
    balance, mismatches, difference = db.execute(
        select(func.sum(actual), func.sum(case((gap != 0, 1), else_=0)), func.sum(func.abs(gap)))
        .select_from(Advertiser)
        .outerjoin(AdAccount, AdAccount.advertiser_id == Advertiser.id)
        .outerjoin(ledger, ledger.c.advertiser_id == Advertiser.id)
    ).one()
    return {
        "currency": "KRW",
        "is_simulated": True,
        "credited": found.get("virtual_credit", 0),
        "charged": -found.get("click_charge", 0),
        "reversed": found.get("click_reversal", 0),
        "balance": int(balance or 0),
        "mismatches": int(mismatches or 0),
        "absolute_gap": int(difference or 0),
        "charge_count": counts.get("click_charge", 0),
        "reversal_count": counts.get("click_reversal", 0),
        "net_spend": -found.get("click_charge", 0) - found.get("click_reversal", 0),
        "as_of": timestamp(utcnow()),
    }


def dashboard(db: Session, days: int) -> dict:
    """광고 전체의 집행 현황. 날짜는 한국 시간이고 오늘을 포함한다."""
    last = (utcnow() + KST).date()
    first = last - timedelta(days=days - 1)
    served = dict(
        db.execute(
            select(AdDailyDelivery.delivery_date, func.sum(AdDailyDelivery.served))
            .where(AdDailyDelivery.delivery_date.between(first, last))
            .group_by(AdDailyDelivery.delivery_date)
        ).all()
    )
    money = _sums(db, AdTransaction.created_at >= _kst_start(first))
    states = Counter(delivery_status(db, row) for row in db.scalars(select(AdCampaign)))
    every = [first + timedelta(days=n) for n in range(days)]
    return {
        "days": days,
        "campaigns": states,
        "waiting": {
            "campaigns": db.scalar(select(func.count(AdCampaign.id)).where(WAITING_CAMPAIGN)),
            "creatives": db.scalar(select(func.count(AdCreative.id)).where(WAITING_REVIEW)),
        },
        "served": int(sum(served.values())),
        "spend": -(money.get("click_charge", 0) + money.get("click_reversal", 0)),
        "balance": int(db.scalar(select(func.sum(AdAccount.balance))) or 0),
        "daily": [{"date": day.isoformat(), "served": int(served.get(day, 0))} for day in every],
        "as_of": timestamp(utcnow()),
    }


def _data(row: AdTransaction) -> dict:
    return {
        "transaction_id": row.id,
        "advertiser_id": row.advertiser_id,
        "type": row.type.upper(),
        "amount": row.amount,
        "balance_after": row.balance_after,
        "campaign_id": row.campaign_id,
        "creative_id": row.creative_id,
        "original_transaction_id": row.reverses_id,
        "reason": row.reason,
        "created_at": timestamp(row.created_at),
        "currency": "KRW",
        "is_simulated": True,
    }


def _ledger(
    first: date | None,
    to: date | None,
    kind: str | None,
    advertiser_id: int | None,
    campaign_id: int | None,
):
    """한국 시간 날짜로 first부터 to 전날까지."""
    stmt = select(AdTransaction)
    if first:
        stmt = stmt.where(AdTransaction.created_at >= _kst_start(first))
    if to:
        stmt = stmt.where(AdTransaction.created_at < _kst_start(to))
    if kind:
        stmt = stmt.where(AdTransaction.type == kind.lower())
    if advertiser_id:
        stmt = stmt.where(AdTransaction.advertiser_id == advertiser_id)
    if campaign_id:
        stmt = stmt.where(AdTransaction.campaign_id == campaign_id)
    return stmt


def transactions(
    db: Session,
    first: date | None,
    to: date | None,
    kind: str | None,
    advertiser_id: int | None,
    campaign_id: int | None,
    page: int,
    size: int,
) -> dict:
    stmt = _ledger(first, to, kind, advertiser_id, campaign_id)
    total = db.scalar(select(func.count()).select_from(stmt.subquery()))
    rows = db.scalars(
        stmt.order_by(AdTransaction.id.desc()).offset((page - 1) * size).limit(size)
    ).all()
    names = dict(
        db.execute(
            select(Advertiser.id, Advertiser.name).where(
                Advertiser.id.in_({row.advertiser_id for row in rows})
            )
        ).all()
    )
    reversed_ids = set(
        db.scalars(
            select(AdTransaction.reverses_id).where(
                AdTransaction.reverses_id.in_([row.id for row in rows])
            )
        )
    )
    return {
        "items": [
            _data(row)
            | {
                "advertiser_name": names[row.advertiser_id],
                "is_reversed": row.id in reversed_ids,
            }
            for row in rows
        ],
        "page": page,
        "size": size,
        "total": total,
    }


def download(
    db: Session,
    first: date | None,
    to: date | None,
    kind: Kind | None,
    advertiser_id: int | None,
    campaign_id: int | None,
) -> StreamingResponse:
    """필터와 무관하게 원거래의 취소 여부를 확인하고 전체 내역을 조금씩 보낸다."""
    tx = AdTransaction
    reversal = aliased(AdTransaction)
    stmt = (
        _ledger(first, to, kind, advertiser_id, campaign_id)
        .with_only_columns(
            tx.id,
            tx.created_at,
            tx.advertiser_id,
            tx.campaign_id,
            tx.creative_id,
            tx.type,
            tx.amount,
            tx.balance_after,
            tx.reverses_id,
            reversal.id.label("refund"),
        )
        .outerjoin(reversal, reversal.reverses_id == tx.id)
        .order_by(tx.id.desc())
        .execution_options(yield_per=500)
    )
    result = db.execute(stmt)

    def chunks():
        with result, StringIO(newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow(
                [
                    "거래 번호",
                    "거래 시각(KST)",
                    "광고주 번호",
                    "캠페인 번호",
                    "소재 번호",
                    "거래 종류",
                    "금액(가상 원)",
                    "거래 후 잔액(가상 원)",
                    "원거래 번호",
                    "취소 여부",
                ]
            )
            yield stream.getvalue().encode("utf-8-sig")
            for rows in result.partitions():
                stream.seek(0)
                stream.truncate()
                for row in rows:
                    writer.writerow(
                        [
                            row.id,
                            (row.created_at + KST).strftime("%Y-%m-%d %H:%M:%S"),
                            row.advertiser_id,
                            row.campaign_id,
                            row.creative_id,
                            row.type.upper(),
                            row.amount,
                            row.balance_after,
                            row.reverses_id,
                            "예" if row.refund is not None else "아니요",
                        ]
                    )
                yield stream.getvalue().encode("utf-8")

    return StreamingResponse(
        chunks(),
        media_type="text/csv",
        headers={
            "Content-Disposition": 'attachment; filename="tmi-ad-billing.csv"',
            "Cache-Control": "no-store",
        },
    )


def adjust(db: Session, user: User, payload: Credit | Reversal, key: str) -> dict:
    # 클릭 과금이 같은 잔액 행을 자주 바꾼다. 권한을 확인하며 연 읽기 시점으로 잠그면 MariaDB가
    # 오류를 내므로, 새 트랜잭션에서 최신 행을 읽는다(SNS의 _begin_counting과 같다).
    actor_id = user.id
    db.commit()
    if db.get_bind().dialect.name != "sqlite":
        db.connection(execution_options={"isolation_level": "READ COMMITTED"})
    original = None
    if isinstance(payload, Reversal):
        original = db.get(AdTransaction, payload.original_transaction_id)
        if (
            original is None
            or original.advertiser_id != payload.advertiser_id
            or original.type != "click_charge"
        ):
            raise not_found("취소할 과금을 찾을 수 없습니다.")
        # 잠그는 순서는 클릭 과금과 같게 캠페인 → 잔액이다.
        db.get(AdCampaign, original.campaign_id, with_for_update=True)
    account = db.get(AdAccount, payload.advertiser_id, with_for_update=True)
    if account is None:
        if db.get(Advertiser, payload.advertiser_id) is None:
            raise not_found("광고주를 찾을 수 없습니다.")
        raise AppError(409, "AD_ACCOUNT_MISSING", "이 광고주의 가상 잔액 계정이 없습니다.")

    amount = -original.amount if original else payload.amount
    wanted = (payload.type.lower(), amount, original.id if original else None, payload.reason)
    before = db.scalar(
        select(AdTransaction).where(
            AdTransaction.advertiser_id == payload.advertiser_id,
            AdTransaction.idempotency_key == key,
        )
    )
    if before is not None:
        if (before.type, before.amount, before.reverses_id, before.reason) != wanted:
            raise AppError(
                409, "IDEMPOTENCY_CONFLICT", "같은 요청 키로 다른 내용을 보낼 수 없습니다."
            )
        return _data(before)
    if original and db.scalar(
        select(AdTransaction.id).where(AdTransaction.reverses_id == original.id)
    ):
        raise AppError(409, "ALREADY_REVERSED", "이미 취소한 과금입니다.")

    balance = account.balance
    account.balance = balance + amount
    row = AdTransaction(
        advertiser_id=payload.advertiser_id,
        type=payload.type.lower(),
        amount=amount,
        balance_after=account.balance,
        campaign_id=original.campaign_id if original else None,
        creative_id=original.creative_id if original else None,
        reverses_id=original.id if original else None,
        idempotency_key=key,
        reason=payload.reason,
        created_by=actor_id,
        created_at=utcnow(),
    )
    db.add(row)
    if original:
        _return_budget(db, original)
    db.flush()
    result = _data(row)
    audit(
        db,
        user,
        "ad.credit" if original is None else "ad.reversal",
        "advertiser",
        payload.advertiser_id,
        {"balance": balance},
        result,
        payload.reason,
    )
    db.commit()
    return result


def _return_budget(db: Session, original: AdTransaction) -> None:
    """클릭이 일어난 시간의 지출에서 빼 예산도 돌려준다."""
    local = original.created_at + KST
    row = AdDailyDelivery
    db.execute(
        update(row)
        .where(
            row.campaign_id == original.campaign_id,
            row.delivery_date == local.date(),
            row.hour == local.hour,
            row.spend >= -original.amount,
        )
        .values(spend=row.spend + original.amount)
        .execution_options(synchronize_session=False)
    )
