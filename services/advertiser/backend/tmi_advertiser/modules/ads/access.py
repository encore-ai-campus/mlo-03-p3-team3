"""광고주 확인과 소유권 검사. 다른 광고주의 번호를 넣으면 404다."""

from typing import Annotated

from fastapi import Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from tmi_advertiser.common.deps import ActiveUser, Db
from tmi_advertiser.core.errors import AppError, forbidden, not_found
from tmi_advertiser.db.base import utcnow
from tmi_advertiser.modules.ads.models import AdCampaign, AdCreative, AdGroup, Advertiser
from tmi_advertiser.modules.posts.models import Post


def registered_advertiser(user: ActiveUser, db: Db) -> Advertiser:
    advertiser = db.scalar(select(Advertiser).where(Advertiser.profile_user_id == user.id))
    if advertiser is None:
        raise forbidden("광고주로 등록된 계정이 아닙니다.")
    return advertiser


# 정지된 광고주도 자기 상태와 사유는 볼 수 있다.
RegisteredAdvertiser = Annotated[Advertiser, Depends(registered_advertiser)]


def current_advertiser(advertiser: RegisteredAdvertiser) -> Advertiser:
    if advertiser.status != "active":
        raise AppError(403, "ADVERTISER_SUSPENDED", "운영팀이 정지한 광고주 계정입니다.")
    return advertiser


CurrentAdvertiser = Annotated[Advertiser, Depends(current_advertiser)]


def blocked(detail: str) -> AppError:
    return AppError(409, "INVALID_TRANSITION", detail)


def invalid(detail: str) -> AppError:
    return AppError(422, "VALIDATION_ERROR", detail)


def own_campaign(
    db: Session, advertiser: Advertiser, campaign_id: int, *, lock: bool = False
) -> AdCampaign:
    stmt = select(AdCampaign).where(
        AdCampaign.id == campaign_id, AdCampaign.advertiser_id == advertiser.id
    )
    row = db.scalar(stmt.with_for_update() if lock else stmt)
    if row is None:
        raise not_found()
    return row


def own_group(db: Session, advertiser: Advertiser, group_id: int) -> AdGroup:
    row = db.scalar(
        select(AdGroup)
        .join(AdCampaign, AdCampaign.id == AdGroup.campaign_id)
        .where(AdGroup.id == group_id, AdCampaign.advertiser_id == advertiser.id)
    )
    if row is None:
        raise not_found()
    return row


def own_creative(
    db: Session, advertiser: Advertiser, creative_id: int
) -> tuple[AdCreative, AdGroup]:
    row = db.execute(
        select(AdCreative, AdGroup)
        .join(AdGroup, AdGroup.id == AdCreative.ad_group_id)
        .join(AdCampaign, AdCampaign.id == AdGroup.campaign_id)
        .where(AdCreative.id == creative_id, AdCampaign.advertiser_id == advertiser.id)
    ).one_or_none()
    if row is None:
        raise not_found()
    return row[0], row[1]


def editable_campaign(db: Session, advertiser: Advertiser, campaign_id: int) -> AdCampaign:
    """고칠 수 있는 캠페인을 잠근다. 심사하는 동안 내용이 바뀌면 다른 광고가 승인된다."""
    row = own_campaign(db, advertiser, campaign_id, lock=True)
    if row.status == "ended":
        raise blocked("끝난 광고는 고칠 수 없습니다.")
    if row.suspended_at is not None:
        raise blocked("운영팀이 중단한 광고는 고칠 수 없습니다.")
    if row.review_status == "pending":
        raise blocked("심사하는 동안에는 고칠 수 없습니다.")
    return row


def reopen(row: AdCampaign) -> None:
    """심사받은 내용이 바뀌면 다시 제출해야 나간다."""
    if row.review_status in ("approved", "rejected"):
        row.review_status, row.status = "draft", "draft"


def is_promotion(row: AdCampaign, landing_type: str | None, owner_id: int) -> bool:
    """SNS에서 낸 게시물 광고. 날짜가 아니라 며칠 동안 홍보할지를 고른다."""
    return landing_type == "post" and row.created_by == owner_id


def linked_post():
    """광고를 누르면 여는 글. 다른 광고의 landing_post_id는 반응을 모으는 광고용 글이라 뺀다."""
    return (Post.id == AdCreative.landing_post_id) & (AdCreative.landing_type == "post")


def expired(row: AdCampaign) -> bool:
    return row.ends_at <= utcnow()
