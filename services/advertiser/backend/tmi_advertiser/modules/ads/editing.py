"""광고주가 직접 광고를 만들고 고쳐 심사에 낸다 (P0, #221)."""

import unicodedata
from typing import Annotated

from fastapi import APIRouter, Query, UploadFile
from sqlalchemy import delete, func, insert, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from tmi_advertiser.common.deps import ActiveUser, Db
from tmi_advertiser.common.ratelimit import limiter
from tmi_advertiser.core.errors import AppError
from tmi_advertiser.db.base import utcnow
from tmi_advertiser.modules.accounts.models import User
from tmi_advertiser.modules.ads.access import (
    CurrentAdvertiser,
    RegisteredAdvertiser,
    blocked,
    editable_campaign,
    expired,
    invalid,
    is_promotion,
    linked_post,
    own_campaign,
    own_creative,
    own_group,
    reopen,
)
from tmi_advertiser.modules.ads.models import (
    HASHTAGS,
    POST_HASHTAGS,
    AdCampaign,
    AdCreative,
    AdGroup,
    AdGroupTarget,
    AdInterest,
    AdPolicy,
    Advertiser,
)
from tmi_advertiser.modules.ads.schemas import (
    CampaignCreate,
    CampaignEdit,
    Creative,
    CreativeCreate,
    CreativeEdit,
    CreativeList,
    Group,
    GroupCreate,
    GroupEdit,
    GroupList,
    GroupTargeting,
    Option,
    Options,
    Profile,
    ProfileEdit,
    TagNames,
    Targeting,
)
from tmi_advertiser.modules.ads.states import CampaignSummary, image_url, present, usage
from tmi_advertiser.modules.media import images, service, storage
from tmi_advertiser.modules.media.service import MediaUploaded
from tmi_advertiser.modules.posts.models import MediaAsset, Post

router = APIRouter(prefix="/api/advertiser", tags=["advertiser"])


def click_price(db: Session) -> int:
    price = db.scalar(
        select(AdPolicy.cpc_amount)
        .where(AdPolicy.effective_from <= utcnow())
        .order_by(AdPolicy.effective_from.desc())
        .limit(1)
    )
    if price is None:
        raise AppError(503, "AD_POLICY_MISSING", "클릭 단가가 아직 정해지지 않았습니다.")
    return price


# ---- 내 정보 ----


def _profile(db: Session, row: Advertiser) -> Profile:
    return Profile(
        advertiser_id=row.id,
        company_name=row.name,
        email=db.get(User, row.profile_user_id).email,
        contact_name=row.contact_name,
        contact_phone=row.contact_phone,
        status="APPROVED" if row.status == "active" else "SUSPENDED",
        suspend_reason=row.suspend_reason,
    )


@router.get("/profile", response_model=Profile)
def profile(advertiser: RegisteredAdvertiser, db: Db) -> Profile:
    return _profile(db, advertiser)


@router.patch("/profile", response_model=Profile)
def edit_profile(payload: ProfileEdit, advertiser: CurrentAdvertiser, db: Db) -> Profile:
    for name, value in payload.changes().items():
        # 빈 칸으로 저장하면 비운 것으로 본다.
        setattr(advertiser, "name" if name == "company_name" else name, value or None)
    db.commit()
    return _profile(db, advertiser)


# ---- 캠페인 ----


def _check(row: AdCampaign, price: int) -> None:
    if row.starts_at >= row.ends_at:
        raise invalid("끝나는 시각은 시작하는 시각보다 늦어야 합니다.")
    if expired(row):
        raise invalid("끝나는 시각은 지금보다 늦어야 합니다.")
    if row.daily_budget > row.total_budget:
        raise invalid("하루 예산은 총예산보다 클 수 없습니다.")
    if row.daily_budget < price:
        raise invalid(f"하루 예산은 클릭 한 번 비용인 {price:,}원보다 적을 수 없습니다.")


@router.post("/campaigns", response_model=CampaignSummary, status_code=201)
def create_campaign(
    payload: CampaignCreate, advertiser: CurrentAdvertiser, db: Db
) -> CampaignSummary:
    price = click_price(db)
    row = AdCampaign(
        **payload.model_dump(exclude={"objective"}),
        advertiser_id=advertiser.id,
        objective="traffic",
        bid_type="cpc",
        # 승인할 때 그 시점의 단가로 다시 정한다.
        bid_amount=price,
        status="draft",
        review_status="draft",
        created_by=advertiser.profile_user_id,
    )
    _check(row, price)
    db.add(row)
    db.commit()
    return present(db, advertiser, [row])[0]


@router.patch("/campaigns/{campaign_id}", response_model=CampaignSummary)
def edit_campaign(
    campaign_id: int, payload: CampaignEdit, advertiser: CurrentAdvertiser, db: Db
) -> CampaignSummary:
    row = editable_campaign(db, advertiser, campaign_id)
    for name, value in payload.changes().items():
        setattr(row, name, value)
    _check(row, click_price(db))
    if row.total_budget < usage(db, [row.id]).get(row.id, (0, 0, 0))[1]:
        raise invalid("총예산은 이미 쓴 금액보다 적을 수 없습니다.")
    reopen(row)
    db.commit()
    return present(db, advertiser, [row])[0]


@router.post("/campaigns/{campaign_id}/submit", response_model=CampaignSummary)
def submit(campaign_id: int, advertiser: CurrentAdvertiser, db: Db) -> CampaignSummary:
    """심사에 낸다. 승인된 캠페인이면 새로 쓰거나 고친 소재만 낸다."""
    row = editable_campaign(db, advertiser, campaign_id)
    creatives = db.scalars(
        select(AdCreative)
        .join(AdGroup, AdGroup.id == AdCreative.ad_group_id)
        .where(
            AdGroup.campaign_id == row.id,
            AdGroup.status == "active",
            AdCreative.enabled.is_(True),
            AdCreative.review_status.in_(("draft", "pending", "approved")),
        )
        .with_for_update()
    ).all()
    drafts = [creative for creative in creatives if creative.review_status == "draft"]
    if not creatives:
        raise AppError(409, "NO_CREATIVE", "켜진 그룹에 켜진 소재가 하나 이상 있어야 합니다.")
    approved = row.review_status == "approved"
    if approved and not drafts:
        raise blocked("새로 심사받을 내용이 없습니다.")
    if expired(row) and not is_promotion(
        row, creatives[0].landing_type, advertiser.profile_user_id
    ):
        raise blocked("끝나는 날이 지났습니다. 기간을 고친 뒤 다시 내세요.")
    for creative in drafts:
        creative.review_status, creative.review_note = "pending", None
    if not approved:
        row.review_status, row.submitted_at = "pending", utcnow()
        row.reviewed_by = row.reviewed_at = row.review_note = None
    db.commit()
    return present(db, advertiser, [row])[0]


# ---- 그룹 ----


@router.get("/targeting/options", response_model=Options)
def options(advertiser: CurrentAdvertiser, db: Db) -> Options:
    rows = db.scalars(
        select(AdInterest).where(AdInterest.is_active.is_(True)).order_by(AdInterest.name)
    )
    return Options(
        interests=[Option(id=row.code, name=row.name) for row in rows],
        placements=[Option(id="FEED", name="홈 피드")],
        cpc_amount=click_price(db),
    )


def _clean_tag(raw: str) -> str:
    """SNS와 같은 방법으로 다듬는다. 저장할 이름은 이 값의 소문자다."""
    return unicodedata.normalize("NFKC", raw).strip().lstrip("#").strip()


def _tag_ids(db: Session, tags: list[str]) -> list[int]:
    """적은 태그의 번호. SNS 글쓰기처럼 처음 보는 태그는 새로 만든다."""
    wanted: dict[str, str] = {}
    for raw in tags:
        shown = _clean_tag(raw)
        if not 1 <= len(shown.lower()) <= 50:
            raise invalid("태그는 1~50자로 적어 주세요.")
        wanted.setdefault(shown.lower(), shown)
    find = select(HASHTAGS.c.id, HASHTAGS.c.review_status)
    ids = []
    for name, shown in wanted.items():
        by_name = find.where(HASHTAGS.c.name == name)
        row = db.execute(by_name).one_or_none()
        if row is None:
            new = {"name": name, "display_name": shown, "review_status": "pending"}
            try:
                with db.begin_nested():
                    db.execute(insert(HASHTAGS).values(**new, created_at=utcnow()))
            except IntegrityError:
                pass  # 그 사이 다른 요청이 같은 태그를 만들었다.
            # 일반 조회에는 방금 다른 요청이 만든 행이 보이지 않아 잠금 조회로 읽는다.
            row = db.execute(by_name.with_for_update(read=True)).one()
        if row.review_status == "rejected":
            raise invalid(f"'{shown}' 태그는 쓸 수 없습니다.")
        ids.append(row.id)
    return ids


@router.get("/targeting/tags", response_model=TagNames)
def find_tags(
    advertiser: CurrentAdvertiser, db: Db, q: Annotated[str, Query(max_length=51)] = ""
) -> TagNames:
    """앞부분이 같은 태그를 글에 많이 쓴 순서로 찾는다. 비우면 많이 쓴 태그를 준다.
    추천일 뿐이고 광고주는 없는 태그도 적을 수 있다."""
    return TagNames(
        items=db.scalars(
            select(HASHTAGS.c.display_name)
            .join(POST_HASHTAGS, POST_HASHTAGS.c.hashtag_id == HASHTAGS.c.id)
            .where(
                HASHTAGS.c.review_status != "rejected",
                HASHTAGS.c.name.startswith(_clean_tag(q).lower(), autoescape=True),
            )
            .group_by(HASHTAGS.c.id, HASHTAGS.c.name, HASHTAGS.c.display_name)
            .order_by(func.count(POST_HASHTAGS.c.post_id).desc(), HASHTAGS.c.name)
            .limit(10)
        ).all()
    )


def _groups(db: Session, rows: list[AdGroup]) -> list[Group]:
    interests: dict[int, list[str]] = {row.id: [] for row in rows}
    tags: dict[int, list[str]] = {row.id: [] for row in rows}
    targets = db.scalars(
        select(AdGroupTarget)
        .where(AdGroupTarget.ad_group_id.in_(interests))
        .order_by(AdGroupTarget.id)
    ).all()
    refs = {target.target_ref for target in targets if target.target_type == "tag"}
    names = (
        dict(
            db.execute(
                select(HASHTAGS.c.id, HASHTAGS.c.display_name).where(HASHTAGS.c.id.in_(refs))
            ).all()
        )
        if refs
        else {}
    )
    for target in targets:
        if target.target_type == "segment":
            interests[target.ad_group_id].append(target.target_value)
        elif target.target_type == "tag" and target.target_ref in names:
            tags[target.ad_group_id].append(names[target.target_ref])
    return [
        Group(
            group_id=row.id,
            campaign_id=row.campaign_id,
            name=row.name,
            enabled=row.status == "active",
            targeting=GroupTargeting(
                interest_ids=interests[row.id],
                placements=[row.placement.upper()],
                tags=tags[row.id],
            ),
        )
        for row in rows
    ]


def _set_targets(db: Session, row: AdGroup, targeting: Targeting) -> None:
    wanted = list(dict.fromkeys(targeting.interest_ids))
    tags = _tag_ids(db, targeting.tags)
    known = set(
        db.scalars(
            select(AdInterest.code).where(
                AdInterest.code.in_(wanted), AdInterest.is_active.is_(True)
            )
        )
    )
    if set(wanted) - known:
        raise invalid("고를 수 없는 관심사가 있습니다. 새로고침한 뒤 다시 골라 주세요.")
    db.execute(delete(AdGroupTarget).where(AdGroupTarget.ad_group_id == row.id))
    db.add_all(
        AdGroupTarget(ad_group_id=row.id, target_type="segment", target_value=code)
        for code in wanted
    )
    db.add_all(AdGroupTarget(ad_group_id=row.id, target_type="tag", target_ref=tag) for tag in tags)
    row.use_interest = bool(wanted or tags)


@router.get("/campaigns/{campaign_id}/groups", response_model=GroupList)
def groups(campaign_id: int, advertiser: CurrentAdvertiser, db: Db) -> GroupList:
    own_campaign(db, advertiser, campaign_id)
    rows = db.scalars(
        select(AdGroup).where(AdGroup.campaign_id == campaign_id).order_by(AdGroup.id)
    ).all()
    return GroupList(items=_groups(db, list(rows)))


@router.post("/campaigns/{campaign_id}/groups", response_model=Group, status_code=201)
def create_group(
    campaign_id: int, payload: GroupCreate, advertiser: CurrentAdvertiser, db: Db
) -> Group:
    campaign = editable_campaign(db, advertiser, campaign_id)
    row = AdGroup(
        campaign_id=campaign.id,
        name=payload.name,
        placement="feed",
        use_interest=False,
        status="active" if payload.enabled else "paused",
    )
    db.add(row)
    db.flush()
    _set_targets(db, row, payload.targeting)
    reopen(campaign)
    db.commit()
    return _groups(db, [row])[0]


@router.get("/ad-groups/{group_id}", response_model=Group)
def group(group_id: int, advertiser: CurrentAdvertiser, db: Db) -> Group:
    return _groups(db, [own_group(db, advertiser, group_id)])[0]


@router.patch("/ad-groups/{group_id}", response_model=Group)
def edit_group(group_id: int, payload: GroupEdit, advertiser: CurrentAdvertiser, db: Db) -> Group:
    row = own_group(db, advertiser, group_id)
    campaign = editable_campaign(db, advertiser, row.campaign_id)
    if payload.name is not None:
        row.name = payload.name
    if payload.enabled is not None:
        row.status = "active" if payload.enabled else "paused"
    if payload.targeting is not None:
        _set_targets(db, row, payload.targeting)
        reopen(campaign)
    db.commit()
    return _groups(db, [row])[0]


# ---- 이미지와 소재 ----


@router.post("/media", response_model=MediaUploaded, status_code=201)
def upload_media(
    file: UploadFile, user: ActiveUser, advertiser: CurrentAdvertiser, db: Db
) -> MediaUploaded:
    limiter.consume(f"media-upload:{user.id}", 20, 60)
    # 한도보다 1바이트만 더 읽어 크기 초과를 판단한다.
    return service.upload(db, user, file.file.read(images.MAX_BYTES + 1))


def _creatives(db: Session, condition) -> list[Creative]:
    return [
        Creative(
            creative_id=row.id,
            group_id=row.ad_group_id,
            name=row.name,
            headline=row.headline,
            body=row.body,
            media_id=row.media_id,
            image_url=image_url(key),
            landing_type=row.landing_type,
            landing_url=row.landing_url,
            link_type=row.link_type,
            post_id=row.landing_post_id if row.landing_type == "post" else None,
            post_title=title,
            enabled=row.enabled,
            review_status=row.review_status.upper(),
            review_version=row.version,
            review_note=row.review_note,
            reviewed_at=row.reviewed_at,
        )
        for row, key, title in db.execute(
            select(AdCreative, MediaAsset.storage_key, Post.title)
            .outerjoin(
                MediaAsset,
                (MediaAsset.id == AdCreative.media_id) & (MediaAsset.status != "deleted"),
            )
            .outerjoin(Post, linked_post())
            .where(condition)
            .order_by(AdCreative.id)
        )
    ]


def _attach(db: Session, advertiser: Advertiser, media_id: int) -> None:
    """내가 올리고 아직 쓰지 않은 사진만 붙인다. 붙이면 업로드 정리 대상에서 빠진다."""
    asset = db.get(MediaAsset, media_id, with_for_update=True, populate_existing=True)
    if (
        asset is None
        or asset.owner_id != advertiser.profile_user_id
        or asset.kind != "image"
        or asset.status != "uploaded"
        or asset.post_id is not None
    ):
        raise invalid("광고에 쓸 수 없는 사진입니다. 사진을 다시 올려 주세요.")
    asset.status = "attached"


@router.get("/ad-groups/{group_id}/creatives", response_model=CreativeList)
def creatives(group_id: int, advertiser: CurrentAdvertiser, db: Db) -> CreativeList:
    own_group(db, advertiser, group_id)
    return CreativeList(items=_creatives(db, AdCreative.ad_group_id == group_id))


@router.post("/ad-groups/{group_id}/creatives", response_model=Creative, status_code=201)
def create_creative(
    group_id: int, payload: CreativeCreate, advertiser: CurrentAdvertiser, db: Db
) -> Creative:
    row = own_group(db, advertiser, group_id)
    campaign = editable_campaign(db, advertiser, row.campaign_id)
    if payload.media_id is not None:
        _attach(db, advertiser, payload.media_id)
    creative = AdCreative(**payload.model_dump(), ad_group_id=row.id, review_status="draft")
    db.add(creative)
    if campaign.review_status == "rejected":
        reopen(campaign)
    db.commit()
    return _creatives(db, AdCreative.id == creative.id)[0]


@router.get("/ad-creatives/{creative_id}", response_model=Creative)
def creative(creative_id: int, advertiser: CurrentAdvertiser, db: Db) -> Creative:
    row, _ = own_creative(db, advertiser, creative_id)
    return _creatives(db, AdCreative.id == row.id)[0]


@router.patch("/ad-creatives/{creative_id}", response_model=Creative)
def edit_creative(
    creative_id: int, payload: CreativeEdit, advertiser: CurrentAdvertiser, db: Db
) -> Creative:
    row, group_row = own_creative(db, advertiser, creative_id)
    campaign = editable_campaign(db, advertiser, group_row.campaign_id)
    # 심사자가 그사이 결정했을 수 있어 잠근 뒤 다시 읽는다.
    db.refresh(row, with_for_update=True)
    sent = payload.changes()
    # 주소만 보내면 그 주소로 연결한다는 뜻이다. 프로필로 바꾸면 주소를 비운다.
    if "landing_url" in sent:
        sent["landing_type"] = "url"
    elif sent.get("landing_type") == "profile":
        sent["landing_url"] = None
    elif sent.get("landing_type") == "url" and row.landing_url is None:
        raise invalid("누르면 열리는 주소를 넣어 주세요.")
    changes = {name: value for name, value in sent.items() if getattr(row, name) != value}
    reviewed = changes.keys() & {
        "headline",
        "body",
        "media_id",
        "landing_type",
        "landing_url",
        "link_type",
    }
    if reviewed and row.review_status == "pending":
        raise blocked("심사하는 동안에는 고칠 수 없습니다.")
    old_key = None
    if "media_id" in changes:
        if changes["media_id"] is not None:
            _attach(db, advertiser, changes["media_id"])
        old = (
            db.get(MediaAsset, row.media_id, with_for_update=True, populate_existing=True)
            if row.media_id
            else None
        )
        # 게시물 광고는 게시물 사진을 함께 쓴다. 게시물의 사진은 지우지 않는다.
        if (
            old is not None
            and old.post_id is None
            and not storage.referenced(db, old.id, excluding_ad=row.id)
        ):
            old.status, old_key = "deleted", old.storage_key
    if "landing_type" in changes and row.landing_type == "post":
        row.landing_post_id = None
    for name, value in changes.items():
        setattr(row, name, value)
    if reviewed:
        row.review_status, row.version = "draft", row.version + 1
        row.reviewed_by = row.reviewed_at = row.review_note = None
        if campaign.review_status == "rejected":
            reopen(campaign)
    db.commit()
    if old_key:
        storage.remove([old_key, storage.thumb_key(old_key)])
    return _creatives(db, AdCreative.id == row.id)[0]
