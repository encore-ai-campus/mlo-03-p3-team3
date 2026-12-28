"""광고 등록·심사·집행 (AD01·AD02, #234). 노출은 ads/serving.py가 맡는다."""

from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from tmi_admin.core.errors import AppError, not_found
from tmi_admin.db.base import utcnow
from tmi_admin.modules.accounts.models import User
from tmi_admin.modules.admin.actions.service import audit, conflict
from tmi_admin.modules.admin.detection.service import rule_value
from tmi_admin.modules.admin.service import page, timestamp
from tmi_admin.modules.ads.admin.schemas import (
    AdvertiserCreate,
    AdvertiserEdit,
    CampaignCreate,
    CampaignEdit,
    CreativeCreate,
    CreativeEdit,
    GroupCreate,
    GroupEdit,
    Review,
    Target,
)
from tmi_admin.modules.ads.models import (
    WAITING_REVIEW,
    AdCampaign,
    AdCreative,
    AdDailyDelivery,
    AdGroup,
    AdGroupTarget,
    Advertiser,
)
from tmi_admin.modules.media import storage
from tmi_admin.modules.moderation.models import DetectionPolicy
from tmi_admin.modules.posts.models import Hashtag, MediaAsset, Post
from tmi_admin.modules.posts.tags import normalize_tag
from tmi_admin.modules.search.models import SearchKeyword

# 심사 결과로 갈 수 있는 상태. 반려한 소재는 내용을 고쳐 다시 심사받는다.
REVIEW_STEPS = {
    "pending": ("approved", "rejected"),
    "approved": ("suspended",),
    "suspended": ("approved", "rejected"),
    "rejected": (),
}


def invalid(detail: str) -> AppError:
    return AppError(422, "VALIDATION_ERROR", detail)


def _locked(db: Session, model, row_id: int):
    row = db.get(model, row_id, with_for_update=True, populate_existing=True)
    if row is None:
        raise not_found()
    return row


def _save(db: Session, user: User, action: str, kind: str, row, before: dict, reason: str) -> dict:
    """변경과 감사 로그를 함께 저장한다. SNS 노출에는 최대 30초 안에 반영된다."""
    db.flush()
    after = PRESENT[kind](db, row)
    audit(db, user, action, kind, row.id, before, after, reason or "광고 관리")
    db.commit()
    return after


# ---- 응답 ----


def advertiser_data(db: Session, row: Advertiser) -> dict:
    return {
        "id": row.id,
        "name": row.name,
        "handle": db.scalar(select(User.handle).where(User.id == row.profile_user_id)),
        "status": row.status,
        "created_at": timestamp(row.created_at),
        "updated_at": timestamp(row.updated_at),
    }


def _state(row: AdCampaign) -> str:
    """종료 시각이 지나면 따로 바꾸지 않아도 종료로 본다. 초안은 초안으로 둔다."""
    return "ended" if row.status in ("active", "paused") and row.ends_at <= utcnow() else row.status


def _spent(db: Session, campaign_id: int) -> tuple[int, int]:
    served, spend = db.execute(
        select(func.sum(AdDailyDelivery.served), func.sum(AdDailyDelivery.spend)).where(
            AdDailyDelivery.campaign_id == campaign_id
        )
    ).one()
    return int(served or 0), int(spend or 0)


def campaign_data(db: Session, row: AdCampaign) -> dict:
    served, spend = _spent(db, row.id)
    return {
        "id": row.id,
        "advertiser_id": row.advertiser_id,
        "name": row.name,
        "objective": row.objective,
        "bid_type": row.bid_type,
        "bid_amount": row.bid_amount,
        "daily_budget": row.daily_budget,
        "total_budget": row.total_budget,
        "starts_at": timestamp(row.starts_at),
        "ends_at": timestamp(row.ends_at),
        "status": _state(row),
        "served": served,
        "spend": spend,
        "created_at": timestamp(row.created_at),
        "updated_at": timestamp(row.updated_at),
    }


def group_data(db: Session, row: AdGroup) -> dict:
    targets = db.scalars(
        select(AdGroupTarget).where(AdGroupTarget.ad_group_id == row.id).order_by(AdGroupTarget.id)
    ).all()
    tag_ids = [t.target_ref for t in targets if t.target_type == "tag"]
    names = (
        dict(
            db.execute(
                select(Hashtag.id, Hashtag.display_name).where(Hashtag.id.in_(tag_ids))
            ).all()
        )
        if tag_ids
        else {}
    )
    return {
        "id": row.id,
        "campaign_id": row.campaign_id,
        "placement": row.placement,
        "frequency_cap_daily": row.frequency_cap_daily,
        "use_interest": row.use_interest,
        "targets": [
            {"type": "tag", "name": names.get(t.target_ref)}
            if t.target_type == "tag"
            else {"type": t.target_type, "keyword_id": t.target_ref}
            for t in targets
        ],
        "status": row.status,
        "created_at": timestamp(row.created_at),
    }


def _detected(db: Session, row: AdCreative) -> list[dict]:
    """게시글에 쓰는 금칙어(M02)·링크(M03) 규칙에 걸린 항목. 심사자가 참고한다."""
    text = f"{row.headline} {row.body}"
    policies = db.scalars(
        select(DetectionPolicy)
        .where(
            DetectionPolicy.is_active.is_(True),
            DetectionPolicy.rule_code.in_(("M02", "M03")),
            DetectionPolicy.target == "post",
        )
        .order_by(DetectionPolicy.rule_code)
    )
    found = ((p, rule_value(p, text)) for p in policies)
    return [
        {"rule_code": p.rule_code, "version": p.version, "observed": value, "severity": p.severity}
        for p, value in found
        if value >= p.threshold
    ]


def creative_data(db: Session, row: AdCreative) -> dict:
    asset = db.get(MediaAsset, row.media_id) if row.media_id else None
    return {
        "id": row.id,
        "ad_group_id": row.ad_group_id,
        "headline": row.headline,
        "body": row.body,
        "media_id": row.media_id,
        "image_url": storage.url_for(asset.storage_key) if asset else None,
        "landing_type": row.landing_type,
        "landing_post_id": row.landing_post_id,
        "review_status": row.review_status,
        "review_note": row.review_note,
        "reviewed_at": timestamp(row.reviewed_at),
        "version": row.version,
        "detected": _detected(db, row),
        "created_at": timestamp(row.created_at),
        "updated_at": timestamp(row.updated_at),
    }


PRESENT = {
    "advertiser": advertiser_data,
    "ad_campaign": campaign_data,
    "ad_group": group_data,
    "ad_creative": creative_data,
}


# ---- 광고주 ----


def list_advertisers(db: Session, limit: int, cursor: str | None, status: str | None) -> dict:
    stmt = select(Advertiser)
    if status:
        stmt = stmt.where(Advertiser.status == status)
    return page(db, stmt, Advertiser, limit, cursor, lambda row: advertiser_data(db, row))


def get_advertiser(db: Session, advertiser_id: int) -> dict:
    row = db.get(Advertiser, advertiser_id)
    if row is None:
        raise not_found()
    return advertiser_data(db, row)


def create_advertiser(db: Session, user: User, payload: AdvertiserCreate) -> dict:
    owner = db.scalar(select(User).where(User.handle == payload.handle))
    if owner is None or owner.status != "active":
        raise invalid("광고주로 등록할 수 있는 회원이 아닙니다.")
    taken = AppError(409, "ALREADY_ADVERTISER", "이미 광고주로 등록된 회원입니다.")
    if db.scalar(select(Advertiser.id).where(Advertiser.profile_user_id == owner.id)):
        raise taken
    row = Advertiser(
        name=payload.name, profile_user_id=owner.id, status="active", created_by=user.id
    )
    db.add(row)
    try:
        return _save(db, user, "ad.create", "advertiser", row, {}, "")
    except IntegrityError:
        db.rollback()
        raise taken from None


def edit_advertiser(db: Session, user: User, advertiser_id: int, payload: AdvertiserEdit) -> dict:
    row = _locked(db, Advertiser, advertiser_id)
    before = advertiser_data(db, row)
    for name, value in payload.changes().items():
        setattr(row, name, value)
    return _save(db, user, "ad.update", "advertiser", row, before, payload.reason)


# ---- 캠페인 ----


def _owned(db: Session, row: AdCampaign) -> dict:
    """누구의 캠페인인지 덧붙인다."""
    owner = advertiser_data(db, db.get(Advertiser, row.advertiser_id))
    return campaign_data(db, row) | {
        "advertiser_name": owner["name"],
        "advertiser_handle": owner["handle"],
    }


def list_campaigns(
    db: Session, limit: int, cursor: str | None, advertiser_id: int | None, status: str | None
) -> dict:
    stmt = select(AdCampaign)
    if advertiser_id:
        stmt = stmt.where(AdCampaign.advertiser_id == advertiser_id)
    if status:
        over = AdCampaign.status.in_(("active", "paused")) & (AdCampaign.ends_at <= utcnow())
        same = AdCampaign.status == status
        stmt = stmt.where(same | over if status == "ended" else same & ~over)
    return page(db, stmt, AdCampaign, limit, cursor, lambda row: _owned(db, row))


def get_campaign(db: Session, campaign_id: int) -> dict:
    """캠페인과 그 아래 광고그룹·소재를 한 번에 준다."""
    row = db.get(AdCampaign, campaign_id)
    if row is None:
        raise not_found()
    groups = db.scalars(
        select(AdGroup).where(AdGroup.campaign_id == campaign_id).order_by(AdGroup.id)
    ).all()
    creatives: dict[int, list[dict]] = {group.id: [] for group in groups}
    for creative in db.scalars(
        select(AdCreative).where(AdCreative.ad_group_id.in_(creatives)).order_by(AdCreative.id)
    ):
        creatives[creative.ad_group_id].append(_review_item(db, creative))
    return _owned(db, row) | {
        "groups": [group_data(db, g) | {"creatives": creatives[g.id]} for g in groups]
    }


def _check_campaign(row: AdCampaign) -> None:
    if row.ends_at <= row.starts_at:
        raise invalid("종료 시각은 시작 시각보다 늦어야 합니다.")
    if row.ends_at <= utcnow():
        raise invalid("종료 시각은 지금보다 늦어야 합니다.")
    if row.daily_budget > row.total_budget:
        raise invalid("하루 예산은 총 예산을 넘을 수 없습니다.")


def create_campaign(db: Session, user: User, payload: CampaignCreate) -> dict:
    advertiser = db.get(Advertiser, payload.advertiser_id)
    if advertiser is None or advertiser.status != "active":
        raise invalid("집행할 수 있는 광고주가 아닙니다.")
    row = AdCampaign(**payload.model_dump(), status="draft", created_by=user.id)
    _check_campaign(row)
    db.add(row)
    return _save(db, user, "ad.create", "ad_campaign", row, {}, "")


def _open_campaign(db: Session, campaign_id: int) -> AdCampaign:
    row = _locked(db, AdCampaign, campaign_id)
    if _state(row) == "ended":
        raise conflict()
    return row


def edit_campaign(db: Session, user: User, campaign_id: int, payload: CampaignEdit) -> dict:
    row = _open_campaign(db, campaign_id)
    before = campaign_data(db, row)
    for name, value in payload.changes().items():
        setattr(row, name, value)
    _check_campaign(row)
    if row.total_budget < before["spend"]:
        raise invalid("총 예산은 이미 쓴 금액보다 적을 수 없습니다.")
    return _save(db, user, "ad.update", "ad_campaign", row, before, payload.reason)


def change_state(db: Session, user: User, campaign_id: int, step: str, reason: str) -> dict:
    """집행한 캠페인은 시작 시각이 되면 노출된다. 시각은 노출할 때 확인한다."""
    row = _open_campaign(db, campaign_id)
    allowed, after = {
        "submit": (("draft",), "active"),
        "pause": (("active",), "paused"),
        "resume": (("paused",), "active"),
        "end": (("draft", "active", "paused"), "ended"),
    }[step]
    if row.status not in allowed:
        raise conflict()
    if after == "active" and not db.scalar(
        select(AdCreative.id)
        .join(AdGroup, AdGroup.id == AdCreative.ad_group_id)
        .where(
            AdGroup.campaign_id == row.id,
            AdGroup.status == "active",
            AdCreative.review_status == "approved",
        )
        .limit(1)
    ):
        raise AppError(409, "NO_APPROVED_CREATIVE", "승인된 소재가 없어 집행할 수 없습니다.")
    if step == "submit":
        _check_campaign(row)
    before = campaign_data(db, row)
    row.status = after
    return _save(db, user, f"ad.{step}", "ad_campaign", row, before, reason)


# ---- 광고그룹 ----


def _target_rows(db: Session, targets: list[Target]) -> list[AdGroupTarget]:
    rows: dict[tuple[str, int], AdGroupTarget] = {}
    for target in targets:
        if target.type == "tag":
            name = normalize_tag(target.name)
            ref = db.scalar(select(Hashtag.id).where(Hashtag.name == name)) if name else None
            if ref is None:
                raise invalid(f"게시글에 쓰인 적이 없는 태그입니다: {target.name}")
        else:
            ref = db.scalar(select(SearchKeyword.id).where(SearchKeyword.id == target.keyword_id))
            if ref is None:
                raise invalid(f"없는 검색어입니다: {target.keyword_id}")
        rows[target.type, ref] = AdGroupTarget(target_type=target.type, target_ref=ref)
    return list(rows.values())


def _check_targeting(placement: str, use_interest: bool, kinds: set[str]) -> None:
    """어디에도 노출되지 않는 조합은 등록할 때 알려 준다."""
    if use_interest and kinds != {"tag"}:
        raise invalid("관심 태그 광고에는 태그를 하나 이상 고르고, 검색어는 넣지 않습니다.")
    if placement == "feed" and kinds and not use_interest:
        raise invalid("피드에는 검색어나 태그 화면이 없어 관심 태그로만 고를 수 있습니다.")
    if placement == "tag" and "keyword" in kinds:
        raise invalid("태그 화면 광고에는 검색어를 넣을 수 없습니다.")


def create_group(db: Session, user: User, campaign_id: int, payload: GroupCreate) -> dict:
    _open_campaign(db, campaign_id)
    targets = _target_rows(db, payload.targets)
    _check_targeting(payload.placement, payload.use_interest, {t.target_type for t in targets})
    row = AdGroup(
        campaign_id=campaign_id, status="active", **payload.model_dump(exclude={"targets"})
    )
    db.add(row)
    db.flush()
    for target in targets:
        target.ad_group_id = row.id
    db.add_all(targets)
    return _save(db, user, "ad.create", "ad_group", row, {}, "")


def edit_group(db: Session, user: User, group_id: int, payload: GroupEdit) -> dict:
    row = _locked(db, AdGroup, group_id)
    _open_campaign(db, row.campaign_id)
    before = group_data(db, row)
    changes = payload.changes()
    targets = (
        _target_rows(db, payload.targets) if changes.pop("targets", None) is not None else None
    )
    for name, value in changes.items():
        setattr(row, name, value)
    kinds = {t.target_type for t in targets} if targets is not None else None
    if kinds is None:
        kinds = {t["type"] for t in before["targets"]}
    _check_targeting(row.placement, row.use_interest, kinds)
    if targets is not None:
        db.execute(delete(AdGroupTarget).where(AdGroupTarget.ad_group_id == row.id))
        for target in targets:
            target.ad_group_id = row.id
        db.add_all(targets)
    return _save(db, user, "ad.update", "ad_group", row, before, payload.reason)


# ---- 소재 ----


def _advertiser_user_id(db: Session, group: AdGroup) -> int:
    return db.scalar(
        select(Advertiser.profile_user_id)
        .join(AdCampaign, AdCampaign.advertiser_id == Advertiser.id)
        .where(AdCampaign.id == group.campaign_id)
    )


def _check_landing(db: Session, row: AdCreative, owner_id: int) -> None:
    if row.landing_type == "profile":
        if row.landing_post_id is not None:
            raise invalid("프로필로 연결하는 광고에는 게시물을 지정하지 않습니다.")
        return
    post = db.get(Post, row.landing_post_id) if row.landing_post_id else None
    if post is None or post.status != "active" or post.author_id != owner_id:
        raise invalid("광고주가 쓴 공개 게시물만 연결할 수 있습니다.")


def _attach_image(db: Session, user: User, owner_id: int, media_id: int) -> None:
    """올린 사람(지금 관리자나 광고주)의 아직 쓰지 않은 사진만 받는다."""
    asset = db.get(MediaAsset, media_id, with_for_update=True, populate_existing=True)
    if (
        asset is None
        or asset.owner_id not in (user.id, owner_id)
        or asset.kind != "image"
        or asset.status != "uploaded"
        or asset.post_id is not None
    ):
        raise invalid("광고에 사용할 수 없는 사진입니다. 사진을 다시 올려 주세요.")
    asset.status = "attached"


def create_creative(db: Session, user: User, group_id: int, payload: CreativeCreate) -> dict:
    group = _locked(db, AdGroup, group_id)
    _open_campaign(db, group.campaign_id)
    owner_id = _advertiser_user_id(db, group)
    row = AdCreative(ad_group_id=group_id, review_status="pending", **payload.model_dump())
    _check_landing(db, row, owner_id)
    if row.media_id is not None:
        _attach_image(db, user, owner_id, row.media_id)
    db.add(row)
    return _save(db, user, "ad.create", "ad_creative", row, {}, "")


def edit_creative(db: Session, user: User, creative_id: int, payload: CreativeEdit) -> dict:
    """내용이 바뀌면 다시 심사받는다. 심사가 끝날 때까지 노출되지 않는다."""
    row = _locked(db, AdCreative, creative_id)
    group = db.get(AdGroup, row.ad_group_id)
    _open_campaign(db, group.campaign_id)
    owner_id = _advertiser_user_id(db, group)
    before = creative_data(db, row)
    old_media = row.media_id
    changes = payload.changes()
    if changes.get("landing_type") == "profile":
        changes.setdefault("landing_post_id", None)
    for name, value in changes.items():
        setattr(row, name, value)
    _check_landing(db, row, owner_id)
    old_key = None
    if row.media_id != old_media:
        if row.media_id is not None:
            _attach_image(db, user, owner_id, row.media_id)
        old = db.get(MediaAsset, old_media) if old_media else None
        # SNS에서 홍보한 광고는 게시물 사진을 함께 쓴다. 게시물의 사진은 지우지 않는다.
        if old is not None and old.post_id is None:
            old.status = "deleted"
            old_key = old.storage_key
    row.review_status, row.version = "pending", row.version + 1
    row.reviewed_by = row.reviewed_at = row.review_note = None
    result = _save(db, user, "ad.update", "ad_creative", row, before, payload.reason)
    if old_key:
        storage.remove([old_key, storage.thumb_key(old_key)])
    return result


def _review_item(db: Session, row: AdCreative) -> dict:
    """심사자가 누가 무엇을 얼마나 알리는지 보고 판단할 수 있게 덧붙인다."""
    group = db.get(AdGroup, row.ad_group_id)
    campaign = db.get(AdCampaign, group.campaign_id)
    advertiser = advertiser_data(db, db.get(Advertiser, campaign.advertiser_id))
    post = db.get(Post, row.landing_post_id) if row.landing_post_id else None
    return creative_data(db, row) | {
        "advertiser_name": advertiser["name"],
        "advertiser_handle": advertiser["handle"],
        "post_title": post.title if post else None,
        "post_status": post.status if post else None,
        "days": max(1, (campaign.ends_at - campaign.starts_at).days),
        "use_interest": group.use_interest,
    }


def list_creatives(db: Session, limit: int, cursor: str | None, review_status: str | None) -> dict:
    stmt = select(AdCreative)
    if review_status == "pending":
        stmt = stmt.where(WAITING_REVIEW)
    elif review_status:
        stmt = stmt.where(AdCreative.review_status == review_status)
    return page(db, stmt, AdCreative, limit, cursor, lambda row: _review_item(db, row))


def review(db: Session, user: User, creative_id: int, payload: Review) -> dict:
    row = _locked(db, AdCreative, creative_id)
    if row.version != payload.version or payload.decision not in REVIEW_STEPS[row.review_status]:
        raise conflict()
    before = creative_data(db, row)
    row.review_status, row.review_note = payload.decision, payload.note or None
    row.reviewed_by, row.reviewed_at = user.id, utcnow()
    return _save(db, user, "ad.review", "ad_creative", row, before, payload.note)
