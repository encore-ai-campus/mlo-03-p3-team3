"""피드 광고 고르기(기획서 §4.16, AD03·AD04·AD08).

광고는 부가 기능이다. 여기서 실패해도 피드는 그대로 나가야 한다.
"""

import logging
import random
import time
from collections.abc import Sequence
from datetime import date, datetime, timedelta
from threading import Lock
from typing import NamedTuple

from sqlalchemy import case, delete, func, select, update
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session, aliased

from tmi_sns.common.event_log import log_event
from tmi_sns.core.config import settings
from tmi_sns.core.errors import AppError, not_found
from tmi_sns.db.base import utcnow
from tmi_sns.modules.accounts.models import Profile, User
from tmi_sns.modules.ads import favorites, token
from tmi_sns.modules.ads.models import (
    AdAccount,
    AdCampaign,
    AdClick,
    AdCreative,
    AdDailyDelivery,
    AdGroup,
    AdGroupTarget,
    AdHiddenCreative,
    AdInterest,
    AdInterestHashtag,
    AdTransaction,
    AdUserFrequency,
    Advertiser,
)
from tmi_sns.modules.ads.schemas import AdCreativeView, AdLanding, AdReactions, AdReason, AdSlot
from tmi_sns.modules.media import storage
from tmi_sns.modules.media.service import avatar_url
from tmi_sns.modules.moderation.models import OPEN_REPORT_STATUSES, Report
from tmi_sns.modules.posts.models import Hashtag, MediaAsset, Post, PostHashtag, PostLike
from tmi_sns.modules.posts.schemas import PostSummary
from tmi_sns.modules.posts.service import bookmarked_post_ids, liked_post_ids
from tmi_sns.modules.posts.tags import normalize_tag
from tmi_sns.modules.search.models import SearchKeyword
from tmi_sns.modules.social.service import blocked_user_ids

logger = logging.getLogger("app.ads")

# 첫 광고는 두 번째 글 다음이라 조금만 내려도 보인다.
SLOT_INDEX = 3
# 글 5개마다 광고 하나. 마지막 광고 뒤에 글이 3개 이상 남아 다음 쪽 첫 광고까지 5개가 된다.
POSTS_PER_AD = 5
INTEREST_DAYS = 30
CANDIDATE_TTL = 30
KST = timedelta(hours=9)
# 같은 광고를 이 안에 다시 누르면 비용을 빼지 않는다. 성과 집계(ad_performance.py)와 같은 값이다.
REPEAT_CLICK = timedelta(seconds=30)
# 같은 회원에게 같은 광고를 이 시간 안에 다시 실으면 하루 횟수를 세지 않는다(#224). 새로 고침만으로
# 광고를 보지도 못하고 횟수를 다 쓰는 일을 막는다.
RECOUNT_AFTER = timedelta(minutes=30)
# 클릭 광고는 누를 때만 지출이 생긴다. 얼마나 나갔는지 볼 때는 노출마다 이만큼 눌린다고 친다.
CLICK_RATE = 0.006
# 덜 나간 캠페인이 뽑힐 확률을 평균의 몇 배까지 올리고 내릴지. 한 캠페인으로 몰리지 않게 막는다.
MOST_LAG = 4


class Candidate(NamedTuple):
    creative_id: int
    headline: str
    body: str
    image_key: str | None
    landing_type: str
    landing_post_id: int | None
    landing_url: str | None
    link_type: str
    advertiser_id: int
    advertiser_user_id: int
    handle: str
    avatar_url: str | None
    campaign_id: int
    bid_type: str
    bid_amount: int
    daily_budget: int
    total_budget: int
    starts_at: datetime
    ends_at: datetime
    frequency_cap: int
    interest_tags: frozenset[int] | None  # 피드에서 None이면 관심 타겟 없음
    search_group_id: int | None = None


class CandidateCache:
    """집행 중인 광고 목록. 광고가 없을 때 피드 요청마다 DB를 묻지 않게 잠시 보관한다."""

    def __init__(self) -> None:
        self._lock = Lock()
        self.clear()

    def clear(self) -> None:
        self._items: list[Candidate] = []
        self._expires = 0.0

    def get(self, db: Session) -> list[Candidate]:
        with self._lock:
            if time.monotonic() >= self._expires:
                self._items = _load_candidates(db)
                self._expires = time.monotonic() + CANDIDATE_TTL
            return self._items


candidate_cache = CandidateCache()


def _interest_tags(db: Session) -> dict[str, list[int]]:
    """광고주가 고르는 관심사마다 묶인 태그."""
    found: dict[str, list[int]] = {}
    for code, tag_id in db.execute(
        select(AdInterestHashtag.interest_code, AdInterestHashtag.hashtag_id)
        .join(AdInterest, AdInterest.code == AdInterestHashtag.interest_code)
        .where(AdInterest.is_active.is_(True))
    ):
        found.setdefault(code, []).append(tag_id)
    return found


def _load_candidates(db: Session) -> list[Candidate]:
    now = utcnow()
    owner, landing, writer = aliased(User), aliased(Post), aliased(User)
    rows = db.execute(
        select(AdCreative, AdGroup, AdCampaign, owner.id, owner.handle, MediaAsset.storage_key)
        .join(AdGroup, AdGroup.id == AdCreative.ad_group_id)
        .join(AdCampaign, AdCampaign.id == AdGroup.campaign_id)
        .join(Advertiser, Advertiser.id == AdCampaign.advertiser_id)
        .join(owner, owner.id == Advertiser.profile_user_id)
        .outerjoin(
            MediaAsset,
            (MediaAsset.id == AdCreative.media_id)
            & (MediaAsset.kind == "image")
            & (MediaAsset.status != "deleted"),
        )
        .outerjoin(
            landing, (landing.id == AdCreative.landing_post_id) & (landing.status == "active")
        )
        .outerjoin(writer, writer.id == landing.author_id)
        .where(
            AdCreative.review_status == "approved",
            AdCreative.enabled.is_(True),
            AdCampaign.review_status == "approved",
            AdCampaign.suspended_at.is_(None),
            AdGroup.status == "active",
            AdGroup.placement.in_(("feed", "search")),
            AdCampaign.status == "active",
            AdCampaign.starts_at <= now + timedelta(seconds=CANDIDATE_TTL),
            AdCampaign.ends_at > now,
            Advertiser.status == "active",
            owner.status == "active",
            # 광고주 자신의 공개 글로만 연결한다.
            (AdCreative.landing_type == "profile")
            | ((AdCreative.landing_type == "url") & AdCreative.landing_url.like("https://%"))
            | ((AdCreative.landing_type == "post") & (writer.id == owner.id)),
        )
    ).all()
    if not rows:
        return []
    targets: dict[int, list[AdGroupTarget]] = {}
    group_ids = {group.id for _, group, *_ in rows}
    for target in db.scalars(select(AdGroupTarget).where(AdGroupTarget.ad_group_id.in_(group_ids))):
        targets.setdefault(target.ad_group_id, []).append(target)
    interests = _interest_tags(db)
    # 광고 카드에 보여 줄 광고주 프로필 사진. 광고주는 몇 되지 않아 한 번에 읽는다.
    owner_ids = {owner_id for _, _, _, owner_id, *_ in rows}
    avatars = {
        profile.user_id: avatar_url(profile)
        for profile in db.scalars(select(Profile).where(Profile.user_id.in_(owner_ids)))
    }

    found = []
    for creative, group, campaign, owner_id, handle, image_key in rows:
        mine = targets.get(group.id, [])
        tags = None
        if group.placement == "search":
            if group.use_interest or not mine:
                continue
        elif group.use_interest:
            tags = frozenset(
                tag
                for t in mine
                for tag in (
                    interests.get(t.target_value, ())
                    if t.target_type == "segment"
                    else [t.target_ref]
                    if t.target_type == "tag" and t.target_ref
                    else ()
                )
            )
        if group.placement == "feed" and (
            (group.use_interest and not tags) or (mine and not group.use_interest)
        ):
            # 피드에는 검색어·태그 문맥이 없다. 맞는 대상인지 알 수 없는 광고는 뺀다.
            continue
        found.append(
            Candidate(
                creative_id=creative.id,
                headline=creative.headline,
                body=creative.body,
                image_key=image_key,
                landing_type=creative.landing_type,
                landing_post_id=creative.landing_post_id,
                landing_url=creative.landing_url,
                link_type=creative.link_type,
                advertiser_id=campaign.advertiser_id,
                advertiser_user_id=owner_id,
                handle=handle,
                avatar_url=avatars.get(owner_id),
                campaign_id=campaign.id,
                bid_type=campaign.bid_type,
                bid_amount=campaign.bid_amount,
                daily_budget=campaign.daily_budget,
                total_budget=campaign.total_budget,
                starts_at=campaign.starts_at,
                ends_at=campaign.ends_at,
                frequency_cap=group.frequency_cap_daily,
                interest_tags=tags,
                search_group_id=group.id if group.placement == "search" else None,
            )
        )
    return found


# ---- 이 요청에 낼 수 있는지 ----


def _within_budget(
    db: Session, items: list[Candidate], today: date, hour: int
) -> tuple[list[Candidate], dict[int, int]]:
    """총 예산과, 지금 시각까지 써도 되는 하루 예산을 모두 넘지 않은 광고와 캠페인별 오늘 노출 수.
    클릭 광고는 예산과 잔액이 클릭 한 번 값보다 적으면 뺀다."""
    balances = dict(
        db.execute(
            select(AdAccount.advertiser_id, AdAccount.balance).where(
                AdAccount.advertiser_id.in_({c.advertiser_id for c in items if c.bid_type == "cpc"})
            )
        ).all()
    )
    spent, served = {}, {}
    for campaign_id, total, day, count in db.execute(
        select(
            AdDailyDelivery.campaign_id,
            func.sum(AdDailyDelivery.spend),
            func.sum(
                case((AdDailyDelivery.delivery_date == today, AdDailyDelivery.spend), else_=0)
            ),
            func.sum(
                case((AdDailyDelivery.delivery_date == today, AdDailyDelivery.served), else_=0)
            ),
        )
        .where(AdDailyDelivery.campaign_id.in_({c.campaign_id for c in items}))
        .group_by(AdDailyDelivery.campaign_id)
    ):
        spent[campaign_id] = (int(total or 0), int(day or 0))
        served[campaign_id] = int(count or 0)

    def allowed(c: Candidate) -> bool:
        total, day = spent.get(c.campaign_id, (0, 0))
        if c.bid_type == "cpc":
            left = min(c.total_budget - total, c.daily_budget - day)
            if min(left, balances.get(c.advertiser_id, 0)) < c.bid_amount:
                return False
        return total < c.total_budget and day < c.daily_budget * (hour + 1) / 24

    return [c for c in items if allowed(c)], served


def _behind_first(items: list[Candidate], served: dict[int, int]) -> list[Candidate]:
    """하루 예산에 비해 오늘 덜 나간 캠페인일수록 앞에 올 확률이 높게 섞는다.

    가장 덜 나간 것을 늘 먼저 내면 같은 때에 온 요청이 모두 한 캠페인에 몰려 무작위를 남긴다.
    """
    used = {}
    for c in items:
        price = c.bid_amount / 1000 if c.bid_type == "cpm" else c.bid_amount * CLICK_RATE
        # 아직 나가지 않은 캠페인끼리도 견줄 수 있게 예산의 0.1%를 더한다.
        used[c.campaign_id] = served.get(c.campaign_id, 0) * price / max(1, c.daily_budget) + 0.001
    average = sum(used.values()) / max(1, len(used))
    turn = {
        campaign_id: random.expovariate(min(MOST_LAG, max(1 / MOST_LAG, average / share)))
        for campaign_id, share in used.items()
    }
    random.shuffle(items)  # 한 캠페인의 소재끼리는 전처럼 무작위다.
    return sorted(items, key=lambda c: turn[c.campaign_id])


def _interests(db: Session, user_id: int, tags: set[int], now: datetime) -> set[int]:
    return set(
        db.scalars(
            select(PostHashtag.hashtag_id)
            .join(PostLike, PostLike.post_id == PostHashtag.post_id)
            .where(
                PostLike.user_id == user_id,
                PostLike.created_at >= now - timedelta(days=INTEREST_DAYS),
                PostHashtag.hashtag_id.in_(tags),
            )
            .distinct()
        )
    )


def _matching_groups(db: Session, items: list[Candidate], query: str) -> set[int]:
    """승인된 문맥과 정확히 일치하는 검색 광고만 고른다. 검색어는 저장하지 않는다."""
    target = AdGroupTarget
    keyword = select(SearchKeyword.id).where(
        SearchKeyword.normalized == query, SearchKeyword.review_status == "approved"
    )
    tag = select(Hashtag.id).where(
        Hashtag.name == normalize_tag(query), Hashtag.review_status == "approved"
    )
    return set(
        db.scalars(
            select(target.ad_group_id).where(
                target.ad_group_id.in_({c.search_group_id for c in items}),
                ((target.target_type == "keyword") & target.target_ref.in_(keyword))
                | ((target.target_type == "tag") & target.target_ref.in_(tag)),
            )
        )
    )


def _eligible(
    db: Session,
    viewer_id: int | None,
    personalized: bool,
    today: date,
    hour: int,
    now: datetime,
    query: str | None = None,
) -> list[tuple[Candidate, int | None]]:
    """(광고, 맞은 관심 태그) 목록. 관심 태그가 맞은 광고, 모두에게 내는 광고, 나머지 순서다.

    같은 순위에서는 하루 예산에 비해 덜 나간 캠페인이 앞에 올 확률이 높다.
    회원이 30분 안에 받은 광고는 맨 뒤로 보낸다. 쪽을 넘겨도 같은 광고가 이어지지 않는다.
    활동이 없는 새 회원에게도 광고가 나가도록 관심 태그가 맞지 않는 광고도 뒤에 붙인다.
    맞춤형 광고를 끈 회원과 비회원에게는 모두에게 내는 광고만 낸다(기획서 U28).
    실험 중인 회원에게는 남보다 자주 좋아요한 주제의 광고를 그보다 앞에 둔다(favorites.py).
    """
    items = [
        c
        for c in candidate_cache.get(db)
        if c.starts_at <= now < c.ends_at and (c.search_group_id is None) == (query is None)
    ]
    if query is not None and items:
        matching = _matching_groups(db, items, query)
        items = [c for c in items if c.search_group_id in matching]
    if viewer_id is None or not personalized:
        items = [c for c in items if c.interest_tags is None]
    if not items:
        return []
    interests: set[int] = set()
    topics: set[frozenset[int]] = set()  # 실험 중인 회원만 채운다.
    recent: set[int] = set()
    if viewer_id is not None:
        away = blocked_user_ids(db, viewer_id) | {viewer_id}
        hidden = set(
            db.scalars(
                select(AdHiddenCreative.creative_id).where(AdHiddenCreative.user_id == viewer_id)
            )
        )
        items = [
            c for c in items if c.advertiser_user_id not in away and c.creative_id not in hidden
        ]
        wanted = {c.interest_tags for c in items if c.interest_tags}
        if wanted and favorites.in_trial(viewer_id):
            since = now - timedelta(days=INTEREST_DAYS)
            interests, topics = favorites.favorites(db, viewer_id, wanted, since)
        elif wanted:
            interests = _interests(db, viewer_id, set().union(*wanted), now)
        counted = {
            campaign_id: (served, last)
            for campaign_id, served, last in db.execute(
                select(
                    AdUserFrequency.campaign_id,
                    AdUserFrequency.served,
                    AdUserFrequency.last_counted_at,
                ).where(
                    AdUserFrequency.user_id == viewer_id, AdUserFrequency.delivery_date == today
                )
            )
        }
        recent = {campaign_id for campaign_id, (_, last) in counted.items() if _recent(last, now)}
        items = [c for c in items if _has_turn(counted.get(c.campaign_id), c.frequency_cap, now)]
    if not items:
        return []
    items = _behind_first(*_within_budget(db, items, today, hour))
    choices = [
        (c, min(c.interest_tags & interests, default=None) if c.interest_tags else None)
        for c in items
    ]
    return sorted(
        choices,
        key=lambda pair: (
            pair[0].campaign_id in recent,
            pair[0].interest_tags not in topics,
            pair[1] is None,
            pair[0].interest_tags is not None,
        ),
    )


# ---- 노출 기록 ----


def _upsert(db: Session, bump, row) -> bool:
    """있으면 올리고 없으면 만든다. 그 사이 다른 요청이 만들었으면 다시 올린다."""
    if db.execute(bump).rowcount:
        return True
    try:
        with db.begin_nested():
            db.add(row)
        return True
    except IntegrityError:
        return bool(db.execute(bump).rowcount)


def _begin_counting(db: Session) -> None:
    """피드를 읽던 트랜잭션을 끝내고 횟수만 올리는 짧은 트랜잭션을 연다.

    MariaDB는 읽기 시점 뒤에 다른 요청이 바꾼 행을 갱신하려 하면 오류를 낸다. 같은 광고가 동시에
    나가면 대부분 여기에 걸리므로, 갱신할 때 최신 행을 보는 READ COMMITTED를 쓴다.
    """
    db.commit()
    if db.get_bind().dialect.name != "sqlite":
        db.connection(execution_options={"isolation_level": "READ COMMITTED"})


def _recent(last: datetime | None, now: datetime) -> bool:
    """마지막으로 센 때부터 RECOUNT_AFTER가 지나지 않았는가."""
    return last is not None and now - last < RECOUNT_AFTER


def _has_turn(counted: tuple[int, datetime | None] | None, cap: int, now: datetime) -> bool:
    """오늘 이 광고를 더 낼 수 있는가. 횟수가 남았거나, 30분 안에 센 광고를 다시 싣는 경우다."""
    if cap < 1:
        return False
    if counted is None:
        return True
    served, last = counted
    return served < cap or _recent(last, now)


def _take_turn(db: Session, viewer_id: int | None, c: Candidate, today: date) -> bool:
    """회원의 하루 횟수를 하나 쓴다. 다 썼으면 False. 비회원은 세지 않는다.

    마지막으로 센 때부터 30분 안에 다시 실으면 세지 않고 낸다. 시각이 비어 있는 행(열을 더하기 전에
    센 것)은 30분이 지난 것으로 본다.
    """
    if c.frequency_cap < 1:
        return False
    if viewer_id is None:
        return True
    now = utcnow()
    row = AdUserFrequency
    key = (row.user_id == viewer_id, row.campaign_id == c.campaign_id, row.delivery_date == today)
    bump = (
        update(row)
        .where(
            *key,
            row.served < c.frequency_cap,
            (row.last_counted_at.is_(None)) | (row.last_counted_at <= now - RECOUNT_AFTER),
        )
        .values(served=row.served + 1, last_counted_at=now)
        .execution_options(synchronize_session=False)
    )
    if db.execute(bump).rowcount:
        return True
    last = db.execute(select(row.last_counted_at).where(*key)).first()
    if last is None:
        try:
            with db.begin_nested():
                db.add(
                    row(
                        user_id=viewer_id,
                        campaign_id=c.campaign_id,
                        delivery_date=today,
                        served=1,
                        last_counted_at=now,
                    )
                )
            return True
        except IntegrityError:
            # 그 사이 다른 요청이 만들었다. 그 요청이 막 셌으면 30분 안이라 세지 않고 낸다.
            if db.execute(bump).rowcount:
                return True
            last = db.execute(select(row.last_counted_at).where(*key)).first()
    return last is not None and _recent(last[0], now)


def _count_delivery(db: Session, c: Candidate, today: date, hour: int) -> None:
    """CPM 지출은 그 시간의 노출 수로 다시 계산한다. CPC 지출은 누를 때 charge_click이 넣는다."""
    row = AdDailyDelivery
    values = [(row.served, row.served + 1), (row.updated_at, utcnow())]
    if c.bid_type == "cpm":
        # MariaDB는 왼쪽부터 대입하므로 served를 올리기 전에 지출을 계산한다.
        values.insert(0, (row.spend, func.floor((row.served + 1) * c.bid_amount / 1000)))
    bump = (
        update(row)
        .where(row.campaign_id == c.campaign_id, row.delivery_date == today, row.hour == hour)
        .ordered_values(*values)
        .execution_options(synchronize_session=False)
    )
    first = c.bid_amount // 1000 if c.bid_type == "cpm" else 0
    _upsert(
        db,
        bump,
        row(campaign_id=c.campaign_id, delivery_date=today, hour=hour, served=1, spend=first),
    )


def _open_slots(db: Session, items: Sequence[PostSummary]) -> list[int]:
    """광고를 넣을 칸. 신고 대기 글과 맞닿은 칸은 뺀다."""
    count = len(items) // POSTS_PER_AD
    beside = {
        slot: {post.id for post in items[slot - 2 : slot]}
        for slot in (SLOT_INDEX + POSTS_PER_AD * n for n in range(count))
    }
    return _safe_slots(db, beside)


def _safe_slots(db: Session, beside: dict[int, set[int]]) -> list[int]:
    reported = set(
        db.scalars(
            select(Report.target_id).where(
                Report.target_type == "post",
                Report.target_id.in_(set().union(*beside.values())),
                Report.status.in_(OPEN_REPORT_STATUSES),
            )
        )
    )
    return [slot for slot, posts in beside.items() if not posts & reported]


def _view(c: Candidate) -> AdCreativeView:
    return AdCreativeView(
        id=c.creative_id,
        headline=c.headline,
        body=c.body,
        image_url=storage.url_for(storage.image_preview_key(c.image_key)) if c.image_key else None,
        landing=AdLanding(
            type=c.landing_type,
            handle=c.handle,
            avatar_url=c.avatar_url,
            post_id=c.landing_post_id if c.landing_type == "post" else None,
            url=c.landing_url if c.landing_type == "url" else None,
            link_type=c.link_type if c.landing_type == "url" else None,
        ),
    )


def _ad_post(db: Session, c: Candidate) -> Post | None:
    """반응을 모을 글. 게시물이 없는 광고는 처음 나갈 때 광고용 글을 만든다."""
    post = db.get(Post, c.landing_post_id) if c.landing_post_id else None
    if c.landing_type == "post":
        return post if post and post.status == "active" else None
    if post is None:
        # 같은 광고가 동시에 처음 나가도 글을 하나만 만든다.
        creative = db.get(AdCreative, c.creative_id, with_for_update=True, populate_existing=True)
        if creative.landing_post_id:
            post = db.get(Post, creative.landing_post_id)
        else:
            post = Post(
                author_id=c.advertiser_user_id, title=c.headline, content=c.body, status="ad"
            )
            db.add(post)
            db.flush()
            creative.landing_post_id = post.id
    # 다시 심사받아 바뀐 문구를 따라간다.
    if (post.title, post.content) != (c.headline, c.body):
        post.title, post.content = c.headline, c.body
    return post


def _reactions(db: Session, viewer: User | None, c: Candidate) -> AdReactions | None:
    """실패해도 광고는 나간다."""
    try:
        with db.begin_nested():
            post = _ad_post(db, c)
            if post is None:
                return None
            db.flush()
            return AdReactions(
                id=post.id,
                like_count=post.like_count,
                comment_count=post.comment_count,
                liked_by_me=post.id in liked_post_ids(db, viewer, [post.id]),
                bookmarked_by_me=post.id in bookmarked_post_ids(db, viewer, [post.id]),
            )
    except SQLAlchemyError as error:
        logger.error("광고의 반응을 준비하지 못함: %s", type(error).__name__)
        return None


def feed_ads(db: Session, viewer: User | None, items: Sequence[PostSummary]) -> list[AdSlot]:
    """피드 한 쪽에 넣을 광고. 글 5개마다 하나이고, 한 쪽에 같은 캠페인은 한 번만 넣는다.

    서명 키가 없으면 광고 기능이 꺼진 것으로 본다.
    """
    if not settings.impression_signing_key or len(items) < POSTS_PER_AD:
        return []
    return _serve(db, viewer, items=items)


def search_ads(db: Session, viewer: User | None, query: str, first_post: int) -> list[AdSlot]:
    """검색 결과 맨 앞 한 칸. 검색어와 태그만 쓰며 회원 행동은 조회하지 않는다."""
    if not settings.impression_signing_key:
        return []
    return _serve(db, viewer, context=(query, first_post))


def _serve(
    db: Session,
    viewer: User | None,
    *,
    items: Sequence[PostSummary] = (),
    context: tuple[str, int] | None = None,
) -> list[AdSlot]:
    viewer_id = viewer.id if viewer else None
    personalized = bool(viewer and viewer.personalized_ads)
    now = utcnow()
    local = now + KST
    today, hour = local.date(), local.hour
    try:
        choices = _eligible(
            db, viewer_id, personalized, today, hour, now, context[0] if context else None
        )
        if not choices:
            return []
        open_slots = _safe_slots(db, {1: {context[1]}}) if context else _open_slots(db, items)
        if not open_slots:
            return []
        # 캠페인마다 하나씩 앞에서부터 고른다.
        first = {}
        for pair in choices:
            first.setdefault(pair[0].campaign_id, pair)
        picked = zip(open_slots, first.values(), strict=False)
        _begin_counting(db)
        # 요청마다 잠그는 순서가 다르면 교착이 나므로 늘 캠페인 번호 순서로 기록한다.
        picked = [
            row
            for row in sorted(picked, key=lambda row: row[1][0].campaign_id)
            if _take_turn(db, viewer_id, row[1][0], today)
        ]
        if not picked:
            db.rollback()
            return []
        for _, (chosen, _) in picked:
            _count_delivery(db, chosen, today, hour)
        ready = [(row, _reactions(db, viewer, row[1][0])) for row in picked]
        slots = []
        # log_event가 커밋하면 격리 수준이 풀리므로, DB를 읽고 쓰는 일을 모두 끝낸 뒤 기록한다.
        for (slot, (chosen, tag_id)), reactions in ready:
            signed, seen = token.issue(
                chosen.creative_id,
                chosen.campaign_id,
                viewer_id,
                tag_id,
                contextual=context is not None,
            )
            log_event(
                "ad.served",
                "ad_creative",
                chosen.creative_id,
                {
                    "user_id": viewer_id,
                    "impression_id": seen.id,
                    "creative_id": chosen.creative_id,
                    "campaign_id": chosen.campaign_id,
                    "placement": "search" if context else "feed",
                    "slot_index": slot,
                    "match_reason": "context"
                    if context
                    else ("general" if tag_id is None else "interest"),
                    "is_personalized": personalized,
                },
                db=db,
            )
            slots.append(
                AdSlot(
                    slot_index=slot,
                    impression_token=signed,
                    creative=_view(chosen),
                    post=reactions,
                )
            )
        return sorted(slots, key=lambda slot: slot.slot_index)
    except SQLAlchemyError as error:
        db.rollback()
        logger.error("광고를 넣지 못함: %s", type(error).__name__)
        return []


# ---- 클릭 비용 (#286) ----


def _left(db: Session, campaign: AdCampaign, today: date) -> int:
    """오늘과 전체 예산 가운데 적게 남은 쪽."""
    row = AdDailyDelivery
    total, day = db.execute(
        select(
            func.coalesce(func.sum(row.spend), 0),
            func.coalesce(func.sum(case((row.delivery_date == today, row.spend), else_=0)), 0),
        ).where(row.campaign_id == campaign.id)
    ).one()
    return max(0, min(campaign.daily_budget - int(day), campaign.total_budget - int(total)))


def _charge(db: Session, seen: token.Impression, now: datetime) -> None:
    # 같은 캠페인의 클릭을 한 번에 하나씩 처리한다. 동시에 눌러도 두 번 빼거나 예산을 넘기지 않는다.
    campaign = db.get(AdCampaign, seen.campaign_id, with_for_update=True, populate_existing=True)
    if campaign is None or campaign.bid_type != "cpc":
        return
    before = db.get(AdClick, seen.id)
    if before is not None:
        before.clicked_at = now
        return
    repeated = seen.user_id is not None and db.scalar(
        select(AdClick.impression_id)
        .where(
            AdClick.user_id == seen.user_id,
            AdClick.creative_id == seen.creative_id,
            AdClick.clicked_at > now - REPEAT_CLICK,
        )
        .limit(1)
    )
    local = now + KST
    # 잠그는 순서는 항상 캠페인 → 잔액이다. 관리자의 과금 취소도 같다.
    account = db.get(
        AdAccount, campaign.advertiser_id, with_for_update=True, populate_existing=True
    )
    balance = account.balance if account else 0
    amount = 0 if repeated else min(campaign.bid_amount, balance, _left(db, campaign, local.date()))
    db.add(
        AdClick(
            impression_id=seen.id,
            campaign_id=seen.campaign_id,
            creative_id=seen.creative_id,
            user_id=seen.user_id,
            charged=amount,
            clicked_at=now,
        )
    )
    if amount:
        row, today, hour = AdDailyDelivery, local.date(), local.hour
        bump = (
            update(row)
            .where(row.campaign_id == campaign.id, row.delivery_date == today, row.hour == hour)
            .values(spend=row.spend + amount, updated_at=now)
            .execution_options(synchronize_session=False)
        )
        new = row(campaign_id=campaign.id, delivery_date=today, hour=hour, served=0, spend=amount)
        _upsert(db, bump, new)
        account.balance = balance - amount
        account.updated_at = now
        db.add(
            AdTransaction(
                advertiser_id=campaign.advertiser_id,
                type="click_charge",
                amount=-amount,
                balance_after=balance - amount,
                campaign_id=campaign.id,
                creative_id=seen.creative_id,
                impression_id=seen.id,
                created_at=now,
            )
        )


def charge_click(db: Session, seen: token.Impression) -> None:
    """CPC 광고의 클릭 비용을 예산과 가상 잔액에서 빼고 원장에 남긴다.
    예산이나 잔액이 모자라면 다음 피드부터 광고가 나가지 않는다.

    광고는 부가 기능이라 실패해도 이벤트 수집을 막지 않는다. CPM 캠페인이면 읽기 한 번으로 끝난다.
    """
    try:
        bid = db.scalar(select(AdCampaign.bid_type).where(AdCampaign.id == seen.campaign_id))
        if bid == "cpc":
            _begin_counting(db)
            _charge(db, seen, utcnow())
        db.commit()
    except SQLAlchemyError as error:
        db.rollback()
        logger.error("클릭 비용을 예산에서 빼지 못함: %s", type(error).__name__)


# ---- 이용자 선택권 (AD08) ----


def hide(db: Session, user: User, creative_id: int) -> None:
    """같은 소재를 다시 보여 주지 않는다. 여러 번 눌러도 결과는 같다."""
    if db.get(AdCreative, creative_id) is None:
        raise not_found("광고를 찾을 수 없습니다.")
    user_id = user.id
    if db.get(AdHiddenCreative, (user_id, creative_id)) is not None:
        return
    db.add(AdHiddenCreative(user_id=user_id, creative_id=creative_id))
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        return
    log_event(
        "ad.hidden",
        "ad_creative",
        creative_id,
        {"user_id": user_id, "creative_id": creative_id},
        db=db,
    )


def unhide(db: Session, user: User, creative_id: int) -> None:
    """숨김을 되돌린다. 숨기지 않은 광고여도 결과는 같다."""
    db.execute(
        delete(AdHiddenCreative).where(
            AdHiddenCreative.user_id == user.id, AdHiddenCreative.creative_id == creative_id
        )
    )
    db.commit()


def why(db: Session, user: User, raw_token: str) -> AdReason:
    seen = token.read(raw_token, user.id)
    if seen is None:
        raise AppError(422, "INVALID_AD_TOKEN", "광고 정보를 확인할 수 없어요. 새로고침해 주세요.")
    if seen.contextual:
        return AdReason(
            reason="context", tag=None, message="지금 검색한 단어나 태그와 관련된 광고예요."
        )
    if seen.tag_id is None:
        return AdReason(
            reason="general",
            tag=None,
            message="특정 관심사와 관계없이 모두에게 보여 주는 광고예요.",
        )
    tag = db.scalar(select(Hashtag.display_name).where(Hashtag.id == seen.tag_id))
    return AdReason(
        reason="interest",
        tag=tag,
        message="최근 30일 동안 좋아요를 누른 글의 태그를 바탕으로 골랐어요.",
    )
