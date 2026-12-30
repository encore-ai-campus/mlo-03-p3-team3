"""광고 등록·심사·집행 (AD01·AD02, #234). 노출은 ads/serving.py가 맡는다."""

import secrets
from datetime import timedelta

from sqlalchemy import case, delete, func, literal, or_, select, union_all
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from tmi_admin.common.outbox import write_event
from tmi_admin.core.errors import AppError, not_found
from tmi_admin.core.security import hash_password
from tmi_admin.db.base import utcnow
from tmi_admin.modules.accounts.models import Profile, User
from tmi_admin.modules.admin.actions.service import audit, conflict
from tmi_admin.modules.admin.detection.service import rule_value
from tmi_admin.modules.admin.service import page, timestamp
from tmi_admin.modules.ads.admin.schemas import (
    AdvertiserAccount,
    AdvertiserCreate,
    AdvertiserEdit,
    CampaignCreate,
    CampaignEdit,
    CampaignReview,
    CreativeCreate,
    CreativeEdit,
    GroupCreate,
    GroupEdit,
    Review,
    Target,
)
from tmi_admin.modules.ads.models import (
    WAITING_CAMPAIGN,
    WAITING_REVIEW,
    AdAccount,
    AdCampaign,
    AdClick,
    AdCreative,
    AdDailyDelivery,
    AdGroup,
    AdGroupTarget,
    AdInterest,
    AdPolicy,
    Advertiser,
)
from tmi_admin.modules.media import storage
from tmi_admin.modules.moderation.models import DetectionPolicy, Report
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
KST = timedelta(hours=9)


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
        "suspend_reason": row.suspend_reason,
        "contact_name": row.contact_name,
        "contact_phone": row.contact_phone,
        "balance": _balance(db, row.id),
        "created_at": timestamp(row.created_at),
        "updated_at": timestamp(row.updated_at),
    }


def _balance(db: Session, advertiser_id: int) -> int:
    return db.scalar(select(AdAccount.balance).where(AdAccount.advertiser_id == advertiser_id)) or 0


def _state(row: AdCampaign) -> str:
    """종료 시각이 지나면 따로 바꾸지 않아도 종료로 본다. 초안은 초안으로 둔다."""
    return "ended" if row.status in ("active", "paused") and row.ends_at <= utcnow() else row.status


def _spent(db: Session, campaign_id: int) -> tuple[int, int, int]:
    """내보낸 횟수, 쓴 금액, 오늘(한국 시간) 쓴 금액."""
    today = (utcnow() + KST).date()
    day = case((AdDailyDelivery.delivery_date == today, AdDailyDelivery.spend), else_=0)
    row = db.execute(
        select(
            func.sum(AdDailyDelivery.served), func.sum(AdDailyDelivery.spend), func.sum(day)
        ).where(AdDailyDelivery.campaign_id == campaign_id)
    ).one()
    return tuple(int(value or 0) for value in row)


def delivery_status(db: Session, row: AdCampaign) -> str:
    """지금 나가고 있는지. 시간과 잔액에 따라 바뀌어 저장하지 않는다."""
    now = utcnow()
    if row.status == "ended" or (row.review_status == "approved" and row.ends_at <= now):
        return "ENDED"
    advertiser = db.get(Advertiser, row.advertiser_id)
    if row.suspended_at is not None or advertiser.status != "active":
        return "SUSPENDED"
    if row.status == "paused":
        return "PAUSED"
    if row.review_status != "approved" or row.starts_at > now:
        return "NOT_STARTED"
    _, total, day = _spent(db, row.id)
    left = min(row.total_budget - total, row.daily_budget - day)
    if row.bid_type == "cpc":
        exhausted = min(left, _balance(db, row.advertiser_id)) < row.bid_amount
    else:
        exhausted = left <= 0
    return "EXHAUSTED" if exhausted else "ACTIVE"


def campaign_data(db: Session, row: AdCampaign) -> dict:
    served, spend, today = _spent(db, row.id)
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
        "review_status": row.review_status.upper(),
        "delivery_status": delivery_status(db, row),
        "submitted_at": timestamp(row.submitted_at),
        "reviewed_at": timestamp(row.reviewed_at),
        "review_note": row.review_note,
        "suspended_at": timestamp(row.suspended_at),
        "suspend_reason": row.suspend_reason,
        "served": served,
        "spend": spend,
        "today_spend": today,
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
    codes = [t.target_value for t in targets if t.target_type == "segment"]
    interests = (
        dict(
            db.execute(
                select(AdInterest.code, AdInterest.name).where(AdInterest.code.in_(codes))
            ).all()
        )
        if codes
        else {}
    )
    return {
        "id": row.id,
        "campaign_id": row.campaign_id,
        "name": row.name,
        "placement": row.placement,
        "frequency_cap_daily": row.frequency_cap_daily,
        "use_interest": row.use_interest,
        "targets": [
            {"type": "tag", "name": names.get(t.target_ref)}
            if t.target_type == "tag"
            else {"type": "interest", "id": t.target_value, "name": interests.get(t.target_value)}
            if t.target_type == "segment"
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
        "name": row.name,
        "headline": row.headline,
        "body": row.body,
        "media_id": row.media_id,
        "image_url": storage.url_for(asset.storage_key) if asset else None,
        "landing_type": row.landing_type,
        # 게시글로 연결하지 않은 광고의 값은 반응을 모으는 광고용 글이라 보여 주지 않는다.
        "landing_post_id": row.landing_post_id if row.landing_type == "post" else None,
        "landing_url": row.landing_url,
        "link_type": row.link_type if row.landing_type == "url" else None,
        "enabled": row.enabled,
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


def list_advertisers(
    db: Session,
    limit: int,
    cursor: str | None,
    status: str | None,
    q: str | None = None,
    number: int | None = None,
) -> dict:
    stmt = select(Advertiser)
    if q:
        stmt = stmt.join(User, User.id == Advertiser.profile_user_id).where(
            or_(
                Advertiser.name.contains(q, autoescape=True),
                User.handle.contains(q.removeprefix("@"), autoescape=True),
            )
        )
    if status:
        stmt = stmt.where(Advertiser.status == status)
    return page(db, stmt, Advertiser, limit, cursor, lambda row: advertiser_data(db, row), number)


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
    try:
        return _register(db, user, owner, payload.name)
    except IntegrityError:
        db.rollback()
        raise taken from None


def _register(db: Session, user: User, owner: User, name: str) -> dict:
    row = Advertiser(name=name, profile_user_id=owner.id, status="active", created_by=user.id)
    db.add(row)
    db.flush()
    db.add(AdAccount(advertiser_id=row.id, balance=0))
    return _save(db, user, "ad.create", "advertiser", row, {}, "")


def _taken(db: Session, payload: AdvertiserAccount) -> AppError | None:
    if db.scalar(select(User.id).where(User.email == payload.email)) is not None:
        return AppError(409, "EMAIL_TAKEN", "이미 가입된 이메일입니다.")
    if db.scalar(select(User.id).where(User.handle == payload.handle)) is not None:
        return AppError(409, "HANDLE_TAKEN", "이미 사용 중인 아이디입니다.")
    return None


def open_advertiser_account(db: Session, user: User, payload: AdvertiserAccount) -> dict:
    """회원과 광고주를 한 트랜잭션에 만든다. 약관은 본인이 동의하는 것이라 기록하지 않는다."""
    if error := _taken(db, payload):
        raise error
    password = secrets.token_urlsafe(12)
    owner = User(email=payload.email, password_hash=hash_password(password), handle=payload.handle)
    owner.profile = Profile(nickname=payload.name)
    db.add(owner)
    try:
        db.flush()
        write_event(db, "account.created", "user", owner.id, {"user_id": owner.id})
        made = _register(db, user, owner, payload.name)
    except IntegrityError:
        # 확인한 뒤 같은 이메일이나 아이디로 먼저 가입한 경우
        db.rollback()
        raise _taken(db, payload) or conflict() from None
    return made | {"temporary_password": password}


def edit_advertiser(db: Session, user: User, advertiser_id: int, payload: AdvertiserEdit) -> dict:
    row = _locked(db, Advertiser, advertiser_id)
    before = advertiser_data(db, row)
    for name, value in payload.changes().items():
        setattr(row, name, value)
    return _save(db, user, "ad.update", "advertiser", row, before, payload.reason)


def suspend_advertiser(
    db: Session, user: User, advertiser_id: int, reason: str, *, stop: bool
) -> dict:
    """정지하면 모든 광고가 멈춘다. 캠페인의 상태는 그대로 두어 해제하면 이어서 나간다."""
    row = _locked(db, Advertiser, advertiser_id)
    if row.status != ("active" if stop else "suspended"):
        raise conflict()
    before = advertiser_data(db, row)
    row.status = "suspended" if stop else "active"
    row.suspend_reason = reason if stop else None
    action = "ad.suspend" if stop else "ad.restore"
    _save(db, user, action, "advertiser", row, before, reason)
    return {
        "advertiser_id": row.id,
        "status": "SUSPENDED" if stop else "APPROVED",
        "suspend_reason": row.suspend_reason,
    }


# ---- 캠페인 ----


def _owned(db: Session, row: AdCampaign) -> dict:
    """누구의 캠페인인지 덧붙인다."""
    owner = advertiser_data(db, db.get(Advertiser, row.advertiser_id))
    return campaign_data(db, row) | {
        "advertiser_name": owner["name"],
        "advertiser_handle": owner["handle"],
        "clicks": db.scalar(
            select(func.count(AdClick.impression_id)).where(AdClick.campaign_id == row.id)
        ),
    }


def _campaign_totals(db: Session, stmt) -> dict:
    """조건에 맞는 모든 캠페인의 누적 결과."""
    found = stmt.with_only_columns(AdCampaign.id)
    served, spend = db.execute(
        select(func.sum(AdDailyDelivery.served), func.sum(AdDailyDelivery.spend)).where(
            AdDailyDelivery.campaign_id.in_(found)
        )
    ).one()
    count, budget = db.execute(
        stmt.with_only_columns(func.count(AdCampaign.id), func.sum(AdCampaign.total_budget))
    ).one()
    clicks = select(func.count(AdClick.impression_id)).where(AdClick.campaign_id.in_(found))
    return {
        "campaigns": count,
        "served": int(served or 0),
        "clicks": db.scalar(clicks),
        "spend": int(spend or 0),
        "total_budget": int(budget or 0),
    }


def list_campaigns(
    db: Session,
    limit: int,
    cursor: str | None,
    advertiser_id: int | None,
    status: str | None,
    review_status: str | None = None,
    number: int | None = None,
) -> dict:
    stmt = select(AdCampaign)
    if review_status:
        stmt = stmt.where(AdCampaign.review_status == review_status)
    if advertiser_id:
        stmt = stmt.where(AdCampaign.advertiser_id == advertiser_id)
    if status:
        over = AdCampaign.status.in_(("active", "paused")) & (AdCampaign.ends_at <= utcnow())
        same = AdCampaign.status == status
        stmt = stmt.where(same | over if status == "ended" else same & ~over)
    result = page(db, stmt, AdCampaign, limit, cursor, lambda row: _owned(db, row), number)
    return result | {"summary": _campaign_totals(db, stmt)} if number else result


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
    data = _owned(db, row)
    balance = _balance(db, row.advertiser_id)
    reasons = []
    if data["delivery_status"] in ("ACTIVE", "EXHAUSTED"):
        minimum = row.bid_amount if row.bid_type == "cpc" else 1
        if row.daily_budget - data["today_spend"] < minimum:
            reasons.append("하루 예산 부족")
        if row.total_budget - data["spend"] < minimum:
            reasons.append("총예산 부족")
        if row.bid_type == "cpc" and balance < minimum:
            reasons.append("광고주 잔액 부족")
        active = [g for g in groups if g.status == "active"]
        if not active:
            reasons.append("활성 그룹 없음")
        elif not any(
            c["enabled"] and c["review_status"] == "approved"
            for g in active
            for c in creatives[g.id]
        ):
            reasons.append("송출 가능한 승인 소재 없음")
        hour = (utcnow() + KST).hour
        if not reasons and data["today_spend"] * 24 >= row.daily_budget * (hour + 1):
            reasons.append("시간대별 예산 배분 대기")
    return data | {
        "delivery_reasons": reasons,
        "low_balance": row.bid_type == "cpc" and balance < 2 * row.bid_amount,
        "groups": [group_data(db, g) | {"creatives": creatives[g.id]} for g in groups],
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
        # 광고주가 직접 만든 캠페인은 심사 화면에서만 승인한다.
        if row.created_by == db.get(Advertiser, row.advertiser_id).profile_user_id:
            raise conflict()
        _check_campaign(row)
    before = campaign_data(db, row)
    row.status = after
    if step == "submit":
        # 운영팀이 등록한 캠페인은 소재 승인이 곧 심사다.
        row.review_status = "approved"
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
    post = db.get(Post, row.landing_post_id) if row.landing_post_id else None
    if row.landing_type == "profile":
        if row.landing_post_id is not None and (
            post is None or post.status != "ad" or post.author_id != owner_id
        ):
            raise invalid("프로필로 연결하는 광고에는 게시물을 지정하지 않습니다.")
        return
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
    if changes.get("landing_type") == "profile" and row.landing_type == "post":
        changes.setdefault("landing_post_id", None)
    for name, value in changes.items():
        setattr(row, name, value)
    _check_landing(db, row, owner_id)
    old_key = None
    if row.media_id != old_media:
        if row.media_id is not None:
            _attach_image(db, user, owner_id, row.media_id)
        old = (
            db.get(MediaAsset, old_media, with_for_update=True, populate_existing=True)
            if old_media
            else None
        )
        # SNS에서 홍보한 광고는 게시물 사진을 함께 쓴다. 게시물의 사진은 지우지 않는다.
        if (
            old is not None
            and old.post_id is None
            and not storage.referenced(db, old.id, excluding_ad=row.id)
        ):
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
    post = db.get(Post, row.landing_post_id) if row.landing_type == "post" else None
    return creative_data(db, row) | {
        "advertiser_name": advertiser["name"],
        "advertiser_handle": advertiser["handle"],
        "post_title": post.title if post else None,
        "post_status": post.status if post else None,
        # 끝나는 날은 23:59에 닫혀서 하루를 올림한다.
        "days": max(1, -((campaign.starts_at - campaign.ends_at) // timedelta(days=1))),
        "use_interest": group.use_interest,
    }


def related_reports(db: Session, creative_id: int) -> dict:
    row = db.get(AdCreative, creative_id)
    if row is None:
        raise not_found()
    owner = _advertiser_user_id(db, db.get(AdGroup, row.ad_group_id))

    def count(kind, target):
        return db.scalar(
            select(func.count())
            .select_from(Report)
            .where(
                Report.target_type == kind, Report.target_id == target, Report.active_marker == 1
            )
        )

    return {
        "account": count("user", owner),
        "post": count("post", row.landing_post_id)
        if row.landing_type == "post" and row.landing_post_id
        else None,
    }


def get_creative(db: Session, creative_id: int) -> dict:
    row = db.get(AdCreative, creative_id)
    if row is None:
        raise not_found()
    return _review_item(db, row)


def list_creatives(
    db: Session,
    limit: int,
    cursor: str | None,
    review_status: str | None,
    number: int | None = None,
) -> dict:
    stmt = select(AdCreative)
    if review_status == "pending":
        stmt = stmt.where(WAITING_REVIEW)
    elif review_status:
        stmt = stmt.where(AdCreative.review_status == review_status)
    return page(db, stmt, AdCreative, limit, cursor, lambda row: _review_item(db, row), number)


def review(db: Session, user: User, creative_id: int, payload: Review) -> dict:
    found = db.get(AdCreative, creative_id)
    if found is None:
        raise not_found()
    # 광고주의 수정과 같은 순서(캠페인 → 소재)로 잠가 서로 기다리지 않게 한다.
    _locked(db, AdCampaign, db.get(AdGroup, found.ad_group_id).campaign_id)
    row = _locked(db, AdCreative, creative_id)
    if row.version != payload.review_version:
        raise AppError(
            409, "VERSION_MISMATCH", "심사하는 동안 내용이 바뀌었습니다. 다시 확인해 주세요."
        )
    if payload.decision not in REVIEW_STEPS.get(row.review_status, ()):
        raise conflict()
    before = creative_data(db, row)
    row.review_status, row.review_note = payload.decision, payload.reason or None
    row.reviewed_by, row.reviewed_at = user.id, utcnow()
    if payload.decision == "rejected":
        _return_campaign(db, user, row)
    return _save(db, user, "ad.review", "ad_creative", row, before, payload.reason)


def _return_campaign(db: Session, user: User, creative: AdCreative) -> None:
    """심사할 소재가 하나도 남지 않은 캠페인도 돌려보낸다.

    심사 중에는 광고주가 고칠 수 없어, 그대로 두면 아무도 손댈 수 없는 광고가 된다.
    """
    db.flush()
    campaign = _locked(db, AdCampaign, db.get(AdGroup, creative.ad_group_id).campaign_id)
    if campaign.review_status != "pending" or db.scalar(_usable(campaign.id, "pending")):
        return
    before = campaign_data(db, campaign)
    campaign.review_status, campaign.review_note = "rejected", creative.review_note
    campaign.reviewed_by, campaign.reviewed_at = user.id, utcnow()
    db.flush()
    after = campaign_data(db, campaign)
    audit(db, user, "ad.review", "ad_campaign", campaign.id, before, after, creative.review_note)


def _usable(campaign_id: int, *more: str):
    """승인됐고(또는 심사 중이고) 광고주가 켜 둔 소재 하나."""
    return (
        select(AdCreative)
        .join(AdGroup, AdGroup.id == AdCreative.ad_group_id)
        .where(
            AdGroup.campaign_id == campaign_id,
            AdGroup.status == "active",
            AdCreative.enabled.is_(True),
            AdCreative.review_status.in_(("approved", *more)),
        )
        .order_by(AdCreative.id)
        .limit(1)
    )


# ---- 캠페인 심사와 강제 중단 ----


def current_policy(db: Session) -> AdPolicy:
    row = db.scalar(
        select(AdPolicy)
        .where(AdPolicy.effective_from <= utcnow())
        .order_by(AdPolicy.effective_from.desc())
        .limit(1)
    )
    if row is None:
        raise AppError(503, "AD_POLICY_MISSING", "클릭 단가가 아직 정해지지 않았습니다.")
    return row


def policy_data(db: Session) -> dict:
    row = current_policy(db)
    return {
        "policy_id": row.id,
        "cpc_amount": row.cpc_amount,
        "review_guide": row.review_guide,
        "effective_from": timestamp(row.effective_from),
    }


def review_campaign(db: Session, user: User, campaign_id: int, payload: CampaignReview) -> dict:
    row = _open_campaign(db, campaign_id)
    if row.review_status != "pending":
        raise conflict()
    before = campaign_data(db, row)
    now = utcnow()
    if payload.decision == "approved":
        creative = db.scalar(_usable(row.id))
        if creative is None:
            raise AppError(409, "NO_APPROVED_CREATIVE", "소재를 먼저 승인해 주세요.")
        owner_id = db.get(Advertiser, row.advertiser_id).profile_user_id
        if creative.landing_type == "post" and row.created_by == owner_id:
            # SNS에서 낸 광고는 며칠 동안 홍보할지만 고른다. 심사를 기다린 시간은 뺀다.
            row.starts_at, row.ends_at = now, now + (row.ends_at - row.starts_at)
        elif row.ends_at <= now:
            raise AppError(409, "INVALID_STATE", "집행 기간이 지나 승인할 수 없습니다.")
        row.status, row.bid_type = "active", "cpc"
        # 정책이 바뀌어도 승인된 캠페인의 단가는 그대로다.
        row.bid_amount = current_policy(db).cpc_amount
    row.review_status, row.review_note = payload.decision, payload.reason or None
    row.reviewed_by, row.reviewed_at = user.id, now
    return _save(db, user, "ad.review", "ad_campaign", row, before, payload.reason)


def suspend_campaign(db: Session, user: User, campaign_id: int, reason: str, *, stop: bool) -> dict:
    """강제 중단. 광고주가 멈추고 다시 켜는 것과 따로 관리해 광고주가 풀 수 없다."""
    row = _open_campaign(db, campaign_id)
    if (row.suspended_at is None) != stop:
        raise conflict()
    before = campaign_data(db, row)
    row.suspended_at = utcnow() if stop else None
    row.suspended_by = user.id if stop else None
    row.suspend_reason = reason if stop else None
    action = "ad.suspend" if stop else "ad.restore"
    return _save(db, user, action, "ad_campaign", row, before, reason)


def list_groups(db: Session, campaign_id: int) -> dict:
    return {
        "items": [
            {key: value for key, value in group.items() if key != "creatives"}
            for group in get_campaign(db, campaign_id)["groups"]
        ]
    }


def review_queue(db: Session, kind: str | None, page: int, size: int) -> dict:
    """심사를 기다리는 캠페인과 소재. 먼저 낸 것부터 보여 준다."""
    parts = {
        "CAMPAIGN": select(
            literal("CAMPAIGN").label("type"),
            AdCampaign.id.label("id"),
            AdCampaign.name.label("name"),
            AdCampaign.id.label("campaign_id"),
            Advertiser.id.label("advertiser_id"),
            Advertiser.name.label("advertiser_name"),
            func.coalesce(AdCampaign.submitted_at, AdCampaign.created_at).label("submitted_at"),
        )
        .join(Advertiser, Advertiser.id == AdCampaign.advertiser_id)
        .where(WAITING_CAMPAIGN),
        "CREATIVE": select(
            literal("CREATIVE"),
            AdCreative.id,
            func.coalesce(AdCreative.name, AdCreative.headline),
            AdCampaign.id,
            Advertiser.id,
            Advertiser.name,
            func.coalesce(AdCampaign.submitted_at, AdCreative.created_at),
        )
        .join(AdGroup, AdGroup.id == AdCreative.ad_group_id)
        .join(AdCampaign, AdCampaign.id == AdGroup.campaign_id)
        .join(Advertiser, Advertiser.id == AdCampaign.advertiser_id)
        .where(WAITING_REVIEW),
    }
    waiting = union_all(*(part for key, part in parts.items() if kind in (None, key))).subquery()
    columns = waiting.c
    names = ("type", "id", "name", "campaign_id", "advertiser_id", "advertiser_name")
    total = db.scalar(select(func.count()).select_from(waiting))
    rows = db.execute(
        select(waiting)
        # 소재를 먼저 승인해야 캠페인을 승인할 수 있다.
        .order_by(list(columns)[6], list(columns)[0].desc(), list(columns)[1])
        .offset((page - 1) * size)
        .limit(size)
    ).all()
    return {
        "items": [
            dict(zip(names, row, strict=False)) | {"submitted_at": timestamp(row[6])}
            for row in rows
        ],
        "page": page,
        "size": size,
        "total": total,
    }
