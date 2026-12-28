"""광고주 사이트: 내 광고 목록, 집행, 성과 (#221). 금액은 응답에 넣지 않는다."""

import logging
from datetime import date, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import func, select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from tmi_advertiser.common.deps import ActiveUser, Db
from tmi_advertiser.common.schemas import UtcTimestamp
from tmi_advertiser.core.errors import AppError, forbidden, not_found
from tmi_advertiser.db.base import utcnow
from tmi_advertiser.modules.ads.models import (
    AdCampaign,
    AdCreative,
    AdDailyDelivery,
    AdGroup,
    Advertiser,
)
from tmi_advertiser.modules.media import storage
from tmi_advertiser.modules.posts.models import MediaAsset, Post

logger = logging.getLogger("app.ads")
router = APIRouter(prefix="/api/advertiser", tags=["advertiser"])
KST = timedelta(hours=9)

State = Literal[
    "preparing", "in_review", "rejected", "ready", "active", "paused", "suspended", "ended"
]


class CampaignSummary(BaseModel):
    id: int
    name: str
    status: str
    # 집행 상태와 심사 결과를 합친 화면용 상태
    state: State
    review_note: str | None
    image_url: str | None
    starts_at: UtcTimestamp
    ends_at: UtcTimestamp
    served: int


class CampaignList(BaseModel):
    advertiser: str
    items: list[CampaignSummary]


class DailyServed(BaseModel):
    date: date
    served: int


class Results(BaseModel):
    viewable: int
    reach: int
    clicks: int


class CampaignDetail(CampaignSummary):
    headline: str | None
    body: str | None
    post_id: int | None
    post_title: str | None
    placement: str | None
    # 비어 있으면 모든 회원에게 보인다.
    tags: list[str]
    submitted_at: UtcTimestamp
    reviewed_at: UtcTimestamp | None
    daily: list[DailyServed]
    results: Results | None


class ReportRow(BaseModel):
    id: int
    name: str
    image_url: str | None
    state: State
    served: int
    results: Results | None


class Report(BaseModel):
    items: list[ReportRow]


class Summary(BaseModel):
    daily: list[DailyServed]
    served: int
    previous_served: int
    # 배치가 집계하기 전이면 None. 0으로 주면 성과가 없는 것으로 읽힌다.
    results: Results | None


def current_advertiser(user: ActiveUser, db: Db) -> Advertiser:
    advertiser = db.scalar(select(Advertiser).where(Advertiser.profile_user_id == user.id))
    if advertiser is None:
        raise forbidden("광고주로 등록된 계정이 아닙니다.")
    if advertiser.status != "active":
        raise AppError(403, "ADVERTISER_SUSPENDED", "운영팀이 정지한 광고주 계정입니다.")
    return advertiser


CurrentAdvertiser = Annotated[Advertiser, Depends(current_advertiser)]


def _ended(row: AdCampaign) -> bool:
    return row.status == "ended" or (row.status in ("active", "paused") and row.ends_at <= utcnow())


def _state(row: AdCampaign, reviews: set[str]) -> State:
    if _ended(row):
        return "ended"
    if "approved" in reviews:
        return "ready" if row.status == "draft" else row.status
    if "pending" in reviews:
        return "in_review"
    if "suspended" in reviews:
        return "suspended"
    return "rejected" if reviews else "preparing"


def _present(db: Session, rows: list[AdCampaign]) -> list[CampaignSummary]:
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
    served = dict(
        db.execute(
            select(AdDailyDelivery.campaign_id, func.sum(AdDailyDelivery.served))
            .where(AdDailyDelivery.campaign_id.in_(ids))
            .group_by(AdDailyDelivery.campaign_id)
        ).all()
    )
    items = []
    for row in rows:
        mine = creatives[row.id]
        state = _state(row, {creative.review_status for creative, _ in mine})
        image_key = next((key for _, key in mine if key), None)
        items.append(
            CampaignSummary(
                id=row.id,
                name=row.name,
                status=row.status,
                state=state,
                review_note=next((c.review_note for c, _ in mine if c.review_note), None)
                if state in ("rejected", "suspended")
                else None,
                image_url=storage.url_for(storage.image_preview_key(image_key))
                if image_key
                else None,
                starts_at=row.starts_at,
                ends_at=row.ends_at,
                served=int(served.get(row.id, 0)),
            )
        )
    return items


@router.get("/campaigns", response_model=CampaignList)
def campaigns(advertiser: CurrentAdvertiser, db: Db) -> CampaignList:
    rows = db.scalars(
        select(AdCampaign)
        .where(AdCampaign.advertiser_id == advertiser.id)
        .order_by(AdCampaign.id.desc())
        .limit(50)
    ).all()
    return CampaignList(advertiser=advertiser.name, items=_present(db, list(rows)))


STEPS = {
    "start": (("ready",), "active"),
    "pause": (("active",), "paused"),
    "resume": (("paused",), "active"),
    "end": (
        ("preparing", "in_review", "rejected", "ready", "active", "paused", "suspended"),
        "ended",
    ),
}


@router.post("/campaigns/{campaign_id}/{step}", response_model=CampaignSummary)
def change_state(
    campaign_id: int,
    step: Literal["start", "pause", "resume", "end"],
    advertiser: CurrentAdvertiser,
    db: Db,
) -> CampaignSummary:
    row = db.scalar(
        select(AdCampaign)
        .where(AdCampaign.id == campaign_id, AdCampaign.advertiser_id == advertiser.id)
        .with_for_update()
    )
    if row is None:
        raise not_found()
    allowed, after = STEPS[step]
    if _present(db, [row])[0].state not in allowed:
        raise AppError(409, "INVALID_STATE", "지금 상태에서는 할 수 없습니다. 새로고침해 주세요.")
    now = utcnow()
    if step == "start" and row.created_by == advertiser.profile_user_id:
        # 광고주가 직접 낸 광고는 심사를 기다린 시간을 빼고 시작한 때부터 기간을 센다.
        row.starts_at, row.ends_at = now, now + (row.ends_at - row.starts_at)
    elif step == "start" and row.ends_at <= now:
        raise AppError(409, "INVALID_STATE", "집행 기간이 지난 광고입니다. 담당자에게 문의하세요.")
    row.status = after
    db.commit()
    return _present(db, [row])[0]


def _results(
    db: Session, advertiser_id: int, first: date, last: date, key: Literal["0", "p.id"] = "0"
) -> dict[int, Results]:
    """분석 DB의 성과. key가 p.id면 캠페인별, 0이면 모두 합친 값이다. 본 사람은 겹치지 않게 센다.
    표나 권한이 아직 없어도 대시보드의 나머지는 보여야 한다."""
    if db.get_bind().dialect.name == "sqlite":
        return {}
    mine = (
        "FROM tmi_analytics.{table} t JOIN tmi.ad_creatives c ON c.id = t.creative_id "
        "JOIN tmi.ad_groups g ON g.id = c.ad_group_id "
        "JOIN tmi.ad_campaigns p ON p.id = g.campaign_id WHERE p.advertiser_id = :advertiser AND "
    )
    params = {
        "advertiser": advertiser_id,
        "first": first,
        "last": last,
        "start": f"{first - timedelta(days=1)} 15:00:00",
        "end": f"{last} 15:00:00",
    }
    try:
        counts = db.execute(
            text(
                f"SELECT {key} AS k, SUM(t.viewable), SUM(t.clicks) "
                + mine.format(table="ad_hourly")
                + "t.bucket_start >= :start AND t.bucket_start < :end GROUP BY k"
            ),
            params,
        ).all()
        reach = db.execute(
            text(
                f"SELECT {key} AS k, COUNT(DISTINCT t.user_id) "
                + mine.format(table="ad_reach_daily")
                + "t.stat_date BETWEEN :first AND :last GROUP BY k"
            ),
            params,
        ).all()
    except SQLAlchemyError:
        db.rollback()
        logger.warning("광고 성과 집계를 읽지 못했습니다.", exc_info=True)
        return {}
    people = dict(tuple(row) for row in reach)
    return {
        k: Results(viewable=int(viewable), reach=people.get(k, 0), clicks=int(clicks))
        for k, viewable, clicks in counts
    }


def _today() -> date:
    return (utcnow() + KST).date()


def _fill(found: dict[date, int], first: date, days: int) -> list[DailyServed]:
    """기록이 없는 날도 0으로 채운다."""
    every = (first + timedelta(days=n) for n in range(days))
    return [DailyServed(date=day, served=found.get(day, 0)) for day in every]


@router.get("/campaigns/{campaign_id}", response_model=CampaignDetail)
def campaign(campaign_id: int, advertiser: CurrentAdvertiser, db: Db) -> CampaignDetail:
    """광고 내용과 대상, 최근 30일 성과."""
    row = db.scalar(
        select(AdCampaign).where(
            AdCampaign.id == campaign_id, AdCampaign.advertiser_id == advertiser.id
        )
    )
    if row is None:
        raise not_found()
    group, creative, post_title = db.execute(
        select(AdGroup, AdCreative, Post.title)
        .outerjoin(AdCreative, AdCreative.ad_group_id == AdGroup.id)
        .outerjoin(Post, Post.id == AdCreative.landing_post_id)
        .where(AdGroup.campaign_id == row.id)
        .order_by(AdGroup.id, AdCreative.id)
        .limit(1)
    ).one_or_none() or (None, None, None)
    tags = (
        db.scalars(
            text(
                "SELECT h.display_name FROM ad_group_targets t JOIN hashtags h "
                "ON h.id = t.target_ref WHERE t.target_type = 'tag' AND t.ad_group_id = :group "
                "ORDER BY t.id"
            ),
            {"group": group.id},
        ).all()
        if group
        else []
    )
    last = _today()
    first = last - timedelta(days=29)
    served = dict(
        db.execute(
            select(AdDailyDelivery.delivery_date, func.sum(AdDailyDelivery.served))
            .where(
                AdDailyDelivery.campaign_id == row.id,
                AdDailyDelivery.delivery_date.between(first, last),
            )
            .group_by(AdDailyDelivery.delivery_date)
        ).all()
    )
    return CampaignDetail(
        **_present(db, [row])[0].model_dump(),
        headline=creative and creative.headline,
        body=creative and creative.body,
        post_id=creative and creative.landing_post_id,
        post_title=post_title,
        placement=group and group.placement,
        tags=list(tags),
        submitted_at=row.created_at,
        reviewed_at=creative and creative.reviewed_at,
        daily=_fill(served, first, 30),
        results=_results(db, advertiser.id, first, last, "p.id").get(row.id),
    )


@router.get("/reports", response_model=Report)
def reports(
    advertiser: CurrentAdvertiser,
    db: Db,
    first: Annotated[date, Query(alias="from")],
    to: date,
) -> Report:
    """광고별 성과. 한국 시간 날짜로 from부터 to 전날까지다."""
    if not timedelta(0) < to - first <= timedelta(days=92):
        raise AppError(422, "INVALID_PERIOD", "조회 기간을 92일 이내로 골라 주세요.")
    last = to - timedelta(days=1)
    served = dict(
        db.execute(
            select(AdDailyDelivery.campaign_id, func.sum(AdDailyDelivery.served))
            .join(AdCampaign, AdCampaign.id == AdDailyDelivery.campaign_id)
            .where(
                AdCampaign.advertiser_id == advertiser.id,
                AdDailyDelivery.delivery_date.between(first, last),
            )
            .group_by(AdDailyDelivery.campaign_id)
        ).all()
    )
    results = _results(db, advertiser.id, first, last, "p.id")
    rows = db.scalars(select(AdCampaign).where(AdCampaign.id.in_(served.keys() | results.keys())))
    items = [
        ReportRow(
            id=item.id,
            name=item.name,
            image_url=item.image_url,
            state=item.state,
            served=int(served.get(item.id, 0)),
            results=results.get(item.id),
        )
        for item in _present(db, list(rows))
    ]
    return Report(items=sorted(items, key=lambda item: (-item.served, -item.id)))


@router.get("/summary", response_model=Summary)
def summary(
    advertiser: CurrentAdvertiser, db: Db, days: Annotated[int, Query(ge=1, le=90)] = 30
) -> Summary:
    """오늘까지 days일(한국 시간)의 일별 전송 수와 직전 같은 기간의 합."""
    last = _today()
    first = last - timedelta(days=days - 1)
    found = {
        day: int(served)
        for day, served in db.execute(
            select(AdDailyDelivery.delivery_date, func.sum(AdDailyDelivery.served))
            .join(AdCampaign, AdCampaign.id == AdDailyDelivery.campaign_id)
            .where(
                AdCampaign.advertiser_id == advertiser.id,
                AdDailyDelivery.delivery_date.between(first - timedelta(days=days), last),
            )
            .group_by(AdDailyDelivery.delivery_date)
        )
    }
    daily = _fill(found, first, days)
    return Summary(
        daily=daily,
        served=sum(row.served for row in daily),
        previous_served=sum(served for day, served in found.items() if day < first),
        results=_results(db, advertiser.id, first, last).get(0),
    )
