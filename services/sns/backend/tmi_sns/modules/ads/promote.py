"""광고주가 SNS에서 자기 게시물을 홍보한다 (#221). 심사는 관리자, 집행은 광고주 사이트가 맡는다."""

from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from tmi_sns.core.errors import AppError, forbidden
from tmi_sns.db.base import utcnow
from tmi_sns.modules.accounts.models import User
from tmi_sns.modules.ads.models import (
    AdCampaign,
    AdCreative,
    AdGroup,
    AdGroupTarget,
    AdPolicy,
    Advertiser,
)
from tmi_sns.modules.ads.schemas import Promotion, PromotionCreate, PromotionList
from tmi_sns.modules.media import storage
from tmi_sns.modules.posts.models import MediaAsset, Post, PostHashtag

# SNS에서는 금액을 묻지 않고 하루 예산을 같은 값으로 넣는다. 금액은 광고주 사이트에서 고친다.
DAILY_BUDGET = 10_000


def _advertiser(user: User):
    return select(Advertiser).where(
        Advertiser.profile_user_id == user.id, Advertiser.status == "active"
    )


def is_advertiser(db: Session, user: User) -> bool:
    return db.scalar(_advertiser(user)) is not None


def _state(campaign: AdCampaign, creative: AdCreative) -> str:
    """화면에 보여 줄 상태. 집행 상태와 심사 결과를 하나로 합친다."""
    if campaign.status == "ended" or (
        campaign.status in ("active", "paused") and campaign.ends_at <= utcnow()
    ):
        return "ended"
    if (
        campaign.suspended_at is not None
        or campaign.review_status == "rejected"
        or creative.review_status in ("rejected", "suspended")
    ):
        return "rejected"
    if campaign.review_status == "pending" or creative.review_status == "pending":
        return "in_review"
    return "ready" if campaign.status == "draft" else campaign.status


def _rows(db: Session, advertiser_id: int, post_id: int | None = None) -> list:
    stmt = (
        select(AdCampaign, AdCreative, MediaAsset.storage_key)
        .join(AdGroup, AdGroup.campaign_id == AdCampaign.id)
        .join(AdCreative, AdCreative.ad_group_id == AdGroup.id)
        .outerjoin(
            MediaAsset, (MediaAsset.id == AdCreative.media_id) & (MediaAsset.status != "deleted")
        )
        .where(AdCampaign.advertiser_id == advertiser_id)
        .order_by(AdCampaign.id.desc(), AdCreative.id)
        .limit(100)
    )
    if post_id is not None:
        stmt = stmt.where(AdCreative.landing_post_id == post_id)
    return list(db.execute(stmt))


def _present(campaign: AdCampaign, creative: AdCreative, image_key: str | None) -> Promotion:
    return Promotion(
        id=campaign.id,
        post_id=creative.landing_post_id if creative.landing_type == "post" else None,
        headline=creative.headline,
        body=creative.body,
        image_url=storage.url_for(storage.image_preview_key(image_key)) if image_key else None,
        state=_state(campaign, creative),
        review_note=campaign.suspend_reason or creative.review_note or campaign.review_note,
        days=max(1, (campaign.ends_at - campaign.starts_at).days),
        created_at=campaign.created_at,
    )


def mine(db: Session, user: User) -> PromotionList:
    advertiser = db.scalar(_advertiser(user))
    if advertiser is None:
        raise forbidden()
    return PromotionList(items=[_present(*row) for row in _rows(db, advertiser.id)])


def _invalid(detail: str) -> AppError:
    return AppError(422, "VALIDATION_ERROR", detail)


def create(db: Session, user: User, payload: PromotionCreate) -> Promotion:
    # 같은 글을 동시에 두 번 내지 못하게 광고주 행을 잠근다.
    advertiser = db.scalar(_advertiser(user).with_for_update())
    if advertiser is None:
        raise forbidden()
    post = db.get(Post, payload.post_id, with_for_update=True, populate_existing=True)
    if post is None or post.status != "active" or post.author_id != user.id:
        raise _invalid("내가 쓴 공개 게시물만 홍보할 수 있습니다.")
    for campaign, creative, _ in _rows(db, advertiser.id, post.id):
        state = _state(campaign, creative)
        if state == "rejected":
            # 고쳐서 다시 내면 반려된 광고는 끝낸다.
            campaign.status = "ended"
        elif state != "ended":
            raise AppError(409, "ALREADY_PROMOTED", "이미 홍보하고 있는 게시물입니다.")

    tags = (
        db.scalars(select(PostHashtag.hashtag_id).where(PostHashtag.post_id == post.id)).all()
        if payload.audience == "interest"
        else []
    )
    if payload.audience == "interest" and not tags:
        raise _invalid("태그가 없는 게시물은 관심 있는 사람을 고를 수 없습니다.")

    now = utcnow()
    price = db.scalar(
        select(AdPolicy.cpc_amount)
        .where(AdPolicy.effective_from <= now)
        .order_by(AdPolicy.effective_from.desc())
        .limit(1)
    )
    if price is None:
        raise AppError(503, "AD_POLICY_MISSING", "아직 광고를 낼 수 없습니다.")
    campaign = AdCampaign(
        advertiser_id=advertiser.id,
        name=payload.headline,
        objective="traffic",
        bid_type="cpc",
        bid_amount=price,
        daily_budget=DAILY_BUDGET,
        total_budget=DAILY_BUDGET * payload.days,
        starts_at=now,
        ends_at=now + timedelta(days=payload.days),
        status="draft",
        review_status="pending",
        submitted_at=now,
        created_by=user.id,
    )
    db.add(campaign)
    db.flush()
    group = AdGroup(
        campaign_id=campaign.id, placement="feed", use_interest=bool(tags), status="active"
    )
    db.add(group)
    db.flush()
    db.add_all(
        AdGroupTarget(ad_group_id=group.id, target_type="tag", target_ref=tag) for tag in tags
    )
    photo = db.scalar(
        select(MediaAsset)
        .where(
            MediaAsset.post_id == post.id,
            MediaAsset.kind == "image",
            MediaAsset.status == "attached",
        )
        .order_by(MediaAsset.sort_order, MediaAsset.id)
        .limit(1)
    )
    creative = AdCreative(
        ad_group_id=group.id,
        headline=payload.headline,
        body=payload.body,
        media_id=photo.id if photo else None,
        landing_type="post",
        landing_post_id=post.id,
        review_status="pending",
    )
    db.add(creative)
    db.commit()
    return _present(campaign, creative, photo.storage_key if photo else None)
