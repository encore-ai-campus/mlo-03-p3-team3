"""광고주 사이트: 내 광고 목록과 집행, 대시보드와 성과 (#221)."""

import logging
from collections import Counter
from datetime import date, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Query
from pydantic import BaseModel
from sqlalchemy import func, select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from tmi_advertiser.common.deps import Db
from tmi_advertiser.common.schemas import UtcTimestamp
from tmi_advertiser.core.errors import AppError
from tmi_advertiser.db.base import utcnow
from tmi_advertiser.modules.ads import insights
from tmi_advertiser.modules.ads.access import (
    CurrentAdvertiser,
    blocked,
    linked_post,
    own_campaign,
)
from tmi_advertiser.modules.ads.billing import SPEND, Page, Size, kst_start, spent
from tmi_advertiser.modules.ads.models import (
    HASHTAGS,
    AdCampaign,
    AdCreative,
    AdDailyDelivery,
    AdGroup,
    AdGroupTarget,
    AdTransaction,
)
from tmi_advertiser.modules.ads.states import (
    CampaignSummary,
    Review,
    State,
    balance_of,
    image_url,
    present,
    today,
)
from tmi_advertiser.modules.posts.models import MediaAsset, Post

logger = logging.getLogger("app.ads")
router = APIRouter(prefix="/api/advertiser", tags=["advertiser"])

Unit = Literal["day", "campaign", "group", "creative"]


class CampaignList(BaseModel):
    advertiser: str
    items: list[CampaignSummary]
    page: int
    size: int
    total: int


class DailyServed(BaseModel):
    date: date
    served: int


class Results(BaseModel):
    viewable: int
    reach: int
    clicks: int
    invalid_clicks: int


class CampaignDetail(CampaignSummary):
    headline: str | None
    body: str | None
    post_id: int | None
    post_title: str | None
    placement: str | None
    tags: list[str]
    created_at: UtcTimestamp
    submitted_at: UtcTimestamp | None
    reviewed_at: UtcTimestamp | None
    daily: list[DailyServed]
    aggregation: Literal["available", "missing", "unavailable"]
    results: Results | None


class ReportRow(BaseModel):
    # group_by=day면 번호 대신 date가 있다.
    id: int | None
    date: date | None
    name: str
    image_url: str | None
    state: State | None
    served: int
    spend: int
    avg_cpc: float | None
    # 화면에서 본 횟수를 아직 집계하지 않았으면 None. 0으로 주면 성과가 없는 것으로 읽힌다.
    ctr: float | None
    cpm: float | None
    results: Results | None


class Report(BaseModel):
    group_by: Unit
    aggregation: Literal["available", "missing", "unavailable"]
    timezone: Literal["Asia/Seoul"] = "Asia/Seoul"
    as_of: UtcTimestamp
    items: list[ReportRow]
    page: int
    size: int
    total: int


class Dashboard(BaseModel):
    daily: list[DailyServed]
    served: int
    previous_served: int
    spend: int
    balance: int
    # 송출 상태별 캠페인 수
    campaigns: dict[str, int]
    aggregation: Literal["available", "missing", "unavailable"]
    results: Results | None


@router.get("/campaigns", response_model=CampaignList)
def campaigns(
    advertiser: CurrentAdvertiser,
    db: Db,
    status: Review | None = None,
    q: Annotated[str | None, Query(max_length=100)] = None,
    page: Page = 1,
    size: Size = 20,
) -> CampaignList:
    stmt = select(AdCampaign).where(AdCampaign.advertiser_id == advertiser.id)
    if status:
        stmt = stmt.where(AdCampaign.review_status == status.lower())
    if q and q.strip():
        stmt = stmt.where(AdCampaign.name.contains(q.strip(), autoescape=True))
    total = db.scalar(select(func.count()).select_from(stmt.subquery()))
    rows = db.scalars(
        stmt.order_by(AdCampaign.id.desc()).offset((page - 1) * size).limit(size)
    ).all()
    return CampaignList(
        advertiser=advertiser.name,
        items=present(db, advertiser, list(rows)),
        page=page,
        size=size,
        total=total,
    )


STEPS = {
    "pause": (("ready", "active", "exhausted"), "paused"),
    "resume": (("paused",), "active"),
    "end": (
        (
            "preparing",
            "in_review",
            "rejected",
            "ready",
            "active",
            "exhausted",
            "paused",
            "suspended",
        ),
        "ended",
    ),
}


@router.post("/campaigns/{campaign_id}/{step}", response_model=CampaignSummary)
def change_state(
    campaign_id: int,
    step: Literal["pause", "resume", "end"],
    advertiser: CurrentAdvertiser,
    db: Db,
) -> CampaignSummary:
    row = own_campaign(db, advertiser, campaign_id, lock=True)
    allowed, after = STEPS[step]
    if present(db, advertiser, [row])[0].state not in allowed:
        raise blocked("지금 상태에서는 할 수 없습니다. 새로고침해 주세요.")
    row.status = after
    db.commit()
    return present(db, advertiser, [row])[0]


# ---- 성과 ----

# 분석 DB의 묶음 기준: (시간별 표, 일별 도달 표)
KEYS: dict[str, tuple[str, str]] = {
    "total": ("0", "0"),
    "day": ("DATE(t.bucket_start + INTERVAL 9 HOUR)", "t.stat_date"),
    "campaign": ("p.id", "p.id"),
    "group": ("g.id", "g.id"),
    "creative": ("c.id", "c.id"),
}


class Scope(BaseModel):
    """조회할 광고. 소유권은 advertiser로 항상 함께 건다."""

    advertiser: int
    campaign: int | None = None
    group: int | None = None
    creative: int | None = None


def _results(
    db: Session, scope: Scope, first: date, last: date, unit: str = "total"
) -> dict[int | date, tuple[int, Results]] | None:
    """묶음별 (내보낸 횟수, 성과). 본 사람은 겹치지 않게 센다.
    표나 권한이 아직 없어도 나머지 화면은 보여야 한다."""
    if db.get_bind().dialect.name == "sqlite":
        return {}
    only = "".join(
        f"AND {column} = :{name} "
        for name, column in (("campaign", "p.id"), ("group", "g.id"), ("creative", "c.id"))
        if getattr(scope, name) is not None
    )
    mine = (
        "FROM tmi_admin.{table} t JOIN tmi_ads.ad_creatives c ON c.id = t.creative_id "
        "JOIN tmi_ads.ad_groups g ON g.id = c.ad_group_id "
        "JOIN tmi_ads.ad_campaigns p ON p.id = g.campaign_id "
        f"WHERE p.advertiser_id = :advertiser {only}AND "
    )
    hourly, daily = KEYS[unit]
    params = scope.model_dump(exclude_none=True) | {
        "first": first,
        "last": last,
        "start": kst_start(first),
        "end": kst_start(last + timedelta(days=1)),
    }
    try:
        counts = db.execute(
            text(
                f"SELECT {hourly} AS k, SUM(t.served), SUM(t.viewable), SUM(t.clicks), "
                "SUM(t.invalid_clicks) "
                + mine.format(table="ad_hourly")
                + "t.bucket_start >= :start AND t.bucket_start < :end GROUP BY k"
            ),
            params,
        ).all()
        reach = db.execute(
            text(
                f"SELECT {daily} AS k, COUNT(DISTINCT t.user_id) "
                + mine.format(table="ad_reach_daily")
                + "t.stat_date BETWEEN :first AND :last GROUP BY k"
            ),
            params,
        ).all()
    except SQLAlchemyError:
        db.rollback()
        logger.warning("광고 성과 집계를 읽지 못했습니다.", exc_info=True)
        return None
    people = dict(tuple(row) for row in reach)
    return {
        k: (
            int(served),
            Results(
                viewable=int(viewable),
                reach=people.get(k, 0),
                clicks=int(clicks),
                invalid_clicks=int(invalid),
            ),
        )
        for k, served, viewable, clicks, invalid in counts
    }


def _summary(db: Session, scope: Scope, first: date, last: date) -> dict:
    found = _results(db, scope, first, last)
    return {
        "aggregation": "unavailable" if found is None else "available" if found else "missing",
        "results": next(iter(found.values()))[1] if found else None,
    }


def _served(
    db: Session, advertiser_id: int, first: date, last: date, unit: str, campaign: int | None = None
) -> dict:
    """운영 DB의 내보낸 횟수. 캠페인과 날짜로만 나눌 수 있다."""
    row = AdDailyDelivery
    key = row.delivery_date if unit == "day" else row.campaign_id
    stmt = (
        select(key, func.sum(row.served))
        .join(AdCampaign, AdCampaign.id == row.campaign_id)
        .where(AdCampaign.advertiser_id == advertiser_id, row.delivery_date.between(first, last))
        .group_by(key)
    )
    if campaign is not None:
        stmt = stmt.where(row.campaign_id == campaign)
    return {k: int(served) for k, served in db.execute(stmt)}


def _spend(db: Session, scope: Scope, first: date, last: date, unit: Unit) -> dict:
    """원장의 묶음별 (광고비, 과금된 클릭 수). 취소한 클릭은 둘 다에서 뺀다."""
    row = AdTransaction
    if unit == "day":
        key = (
            func.date(row.created_at, "+9 hours")
            if db.get_bind().dialect.name == "sqlite"
            else func.date(func.timestampadd(text("HOUR"), 9, row.created_at))
        )
    else:
        key = {
            "campaign": row.campaign_id,
            "group": AdCreative.ad_group_id,
            "creative": row.creative_id,
        }[unit]
    stmt = (
        select(key, row.type, func.sum(row.amount), func.count())
        .join(AdCreative, AdCreative.id == row.creative_id)
        .where(
            row.advertiser_id == scope.advertiser,
            row.type.in_(SPEND),
            row.created_at >= kst_start(first),
            row.created_at < kst_start(last + timedelta(days=1)),
        )
        .group_by(key, row.type)
    )
    for wanted, column in (
        (scope.campaign, row.campaign_id),
        (scope.group, AdCreative.ad_group_id),
        (scope.creative, row.creative_id),
    ):
        if wanted is not None:
            stmt = stmt.where(column == wanted)
    found: dict = {}
    for k, kind, amount, count in db.execute(stmt):
        k = date.fromisoformat(k) if isinstance(k, str) else k
        money, clicks = found.get(k, (0, 0))
        found[k] = (money - int(amount), clicks + (count if kind == "click_charge" else -count))
    return found


def _fill(found: dict[date, int], first: date, days: int) -> list[DailyServed]:
    """기록이 없는 날도 0으로 채운다."""
    every = (first + timedelta(days=n) for n in range(days))
    return [DailyServed(date=day, served=found.get(day, 0)) for day in every]


@router.get("/campaigns/{campaign_id}", response_model=CampaignDetail)
def campaign(campaign_id: int, advertiser: CurrentAdvertiser, db: Db) -> CampaignDetail:
    """광고 내용과 대상, 최근 30일 성과."""
    row = own_campaign(db, advertiser, campaign_id)
    group, creative, post_id, post_title = db.execute(
        select(AdGroup, AdCreative, Post.id, Post.title)
        .outerjoin(AdCreative, AdCreative.ad_group_id == AdGroup.id)
        .outerjoin(Post, linked_post())
        .where(AdGroup.campaign_id == row.id)
        .order_by(AdGroup.id, AdCreative.id)
        .limit(1)
    ).one_or_none() or (None, None, None, None)
    tags = (
        db.scalars(
            select(HASHTAGS.c.display_name)
            .join(AdGroupTarget, AdGroupTarget.target_ref == HASHTAGS.c.id)
            .where(AdGroupTarget.target_type == "tag", AdGroupTarget.ad_group_id == group.id)
            .order_by(AdGroupTarget.id)
        ).all()
        if group
        else []
    )
    last = today()
    first = last - timedelta(days=29)
    served = _served(db, advertiser.id, first, last, "day", row.id)
    scope = Scope(advertiser=advertiser.id, campaign=row.id)
    return CampaignDetail(
        **present(db, advertiser, [row])[0].model_dump(),
        headline=creative and creative.headline,
        body=creative and creative.body,
        post_id=post_id,
        post_title=post_title,
        placement=group and group.placement,
        tags=list(tags),
        created_at=row.created_at,
        submitted_at=row.submitted_at,
        reviewed_at=row.reviewed_at,
        daily=_fill(served, first, 30),
        **_summary(db, scope, first, last),
    )


def _labels(db: Session, unit: Unit, ids: list[int]) -> dict[int, tuple[str, str | None]]:
    """그룹·소재의 이름과 이미지."""
    if unit == "group":
        return {
            row.id: (row.name or f"그룹 {row.id}", None)
            for row in db.scalars(select(AdGroup).where(AdGroup.id.in_(ids)))
        }
    return {
        row.id: (row.name or row.headline, image_url(key))
        for row, key in db.execute(
            select(AdCreative, MediaAsset.storage_key)
            .outerjoin(
                MediaAsset,
                (MediaAsset.id == AdCreative.media_id) & (MediaAsset.status != "deleted"),
            )
            .where(AdCreative.id.in_(ids))
        )
    }


@router.get("/reports/insights")
def read_insights(
    advertiser: CurrentAdvertiser,
    db: Db,
    first: Annotated[date, Query(alias="from")],
    to: date,
    group_by: insights.Group = "creative",
    audience: insights.Audience = insights.DEFAULT_AUDIENCE,
) -> dict:
    if not timedelta(0) < to - first <= timedelta(days=92):
        raise AppError(422, "INVALID_PERIOD", "조회 기간을 92일 이내로 골라 주세요.")
    return insights.read(db, advertiser.id, first, to - timedelta(days=1), group_by, audience)


@router.get("/reports", response_model=Report)
def reports(
    advertiser: CurrentAdvertiser,
    db: Db,
    first: Annotated[date, Query(alias="from")],
    to: date,
    group_by: Unit = "campaign",
    campaign_id: Annotated[int | None, Query(gt=0)] = None,
    group_id: Annotated[int | None, Query(gt=0)] = None,
    creative_id: Annotated[int | None, Query(gt=0)] = None,
    page: Page = 1,
    size: Size = 20,
) -> Report:
    """기간별 성과. 한국 시간 날짜로 from부터 to 전날까지다."""
    if not timedelta(0) < to - first <= timedelta(days=92):
        raise AppError(422, "INVALID_PERIOD", "조회 기간을 92일 이내로 골라 주세요.")
    last = to - timedelta(days=1)
    scope = Scope(
        advertiser=advertiser.id, campaign=campaign_id, group=group_id, creative=creative_id
    )
    found = _results(db, scope, first, last, group_by)
    aggregation = "unavailable" if found is None else "available" if found else "missing"
    found = found or {}
    spend = _spend(db, scope, first, last, group_by)
    if group_by in ("day", "campaign") and group_id is None and creative_id is None:
        served = _served(db, advertiser.id, first, last, group_by, campaign_id)
    else:
        served = {key: count for key, (count, _) in found.items()}
    keys = served.keys() | found.keys() | spend.keys()
    order = (
        sorted(keys, reverse=True)
        if group_by == "day"
        else sorted(keys, key=lambda key: (-served.get(key, 0), -key))
    )
    shown = order[(page - 1) * size : page * size]
    own = {}
    if group_by == "campaign":
        rows = db.scalars(select(AdCampaign).where(AdCampaign.id.in_(shown))).all()
        own = {item.id: item for item in present(db, advertiser, list(rows))}
    labels = _labels(db, group_by, shown) if group_by in ("group", "creative") else {}
    items = []
    for key in shown:
        money, charged = spend.get(key, (0, 0))
        result = found[key][1] if key in found else None
        viewable = result.viewable if result else 0
        name, image = labels.get(key, (str(key), None))
        if key in own:
            name, image = own[key].name, own[key].image_url
        items.append(
            ReportRow(
                id=None if group_by == "day" else key,
                date=key if group_by == "day" else None,
                name=name,
                image_url=image,
                state=own[key].state if key in own else None,
                served=served.get(key, 0),
                spend=money,
                avg_cpc=round(money / charged, 2) if charged else None,
                ctr=round(result.clicks / viewable, 4) if viewable else None,
                cpm=round(money / viewable * 1000, 2) if viewable else None,
                results=result,
            )
        )
    return Report(
        group_by=group_by,
        aggregation=aggregation,
        as_of=utcnow(),
        items=items,
        page=page,
        size=size,
        total=len(order),
    )


@router.get("/dashboard", response_model=Dashboard)
def dashboard(
    advertiser: CurrentAdvertiser, db: Db, days: Annotated[int, Query(ge=1, le=90)] = 30
) -> Dashboard:
    """오늘까지 days일(한국 시간)의 일별 전송 수와 직전 같은 기간의 합, 잔액과 광고비."""
    last = today()
    first = last - timedelta(days=days - 1)
    found = _served(db, advertiser.id, first - timedelta(days=days), last, "day")
    daily = _fill(found, first, days)
    rows = db.scalars(select(AdCampaign).where(AdCampaign.advertiser_id == advertiser.id)).all()
    return Dashboard(
        daily=daily,
        served=sum(row.served for row in daily),
        previous_served=sum(served for day, served in found.items() if day < first),
        spend=spent(db, advertiser.id, AdTransaction.created_at >= kst_start(first)),
        balance=balance_of(db, advertiser.id),
        campaigns=Counter(item.delivery_status for item in present(db, advertiser, list(rows))),
        **_summary(db, Scope(advertiser=advertiser.id), first, last),
    )
