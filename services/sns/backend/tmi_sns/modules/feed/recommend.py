"""추천 피드(#157). 인기·팔로우·발굴 후보를 자리에 나눠 담고, 새로 들어올 때마다 다시 섞는다.

참고한 원본, 쓰는 이유, 바꾼 값은 docs/design/recommendation-reference.md에 있다.
"""

import logging
import math
import random
import re
import time
import uuid
from bisect import bisect_left, bisect_right
from collections import Counter, deque
from collections.abc import Iterable
from datetime import datetime, timedelta
from threading import Lock
from typing import Any, NamedTuple

from sqlalchemy import and_, func, or_, select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from tmi_sns.common.event_log import log_event
from tmi_sns.common.schemas import UserSummary
from tmi_sns.core.config import settings
from tmi_sns.core.pagination import MAX_CURSOR_IDS, decode_extra, decode_ids, encode_ids
from tmi_sns.db.base import utcnow
from tmi_sns.modules.accounts.models import User
from tmi_sns.modules.feed import interest
from tmi_sns.modules.feed.related import related_tags
from tmi_sns.modules.posts.hidden import hidden_post_ids
from tmi_sns.modules.posts.models import Post, PostHashtag, Repost
from tmi_sns.modules.posts.schemas import PostPage
from tmi_sns.modules.posts.service import ranked_page
from tmi_sns.modules.social.models import Follow
from tmi_sns.modules.social.service import blocked_user_ids, summary

logger = logging.getLogger(__name__)

# 20자리: 인기(P) 1, 팔로우(F) 6, 관심 태그(T, I) 12, 발굴(D) 1.
SLOTS = "IFTPFTIIFTIFTIIFTIFD"
# 첫 글은 내 관심 태그의 글이다. 관심을 모르면 I라서 전처럼 인기 글이 된다.
# 후보가 모자라면 다음 순서로 채운다.
# 관심 태그의 글이 모자라면 이어진 태그(R)의 글을 먼저 쓴다.
# 관심을 모르면 T와 R이 비어, T는 D와, I는 P와 똑같이 움직인다.
# 팔로우 자리는 팔로우한 사람이 쓴 글이 먼저고, 남는 자리에만 그 사람이 리포스트한 글(S)을 쓴다.
FALLBACK = {"P": "PDF", "F": "FSPD", "D": "DPF", "T": "TRDPF", "I": "TRPDF"}
SOURCES = {"P": "popular", "F": "following", "D": "discovery", "S": "repost"}
# 관심 태그 하나는 이어지는 20자리에 이만큼만 나온다. 같은 관심 태그의 글은 붙여 놓지 않는다.
SAME_TAG_LIMIT = 4
# 자리나 후보를 고르는 규칙을 바꾸면 숫자를 올린다. 기록을 규칙별로 나누는 기준이다.
# 관심을 반영하지 않으면 slots-1과 결과가 같다. 관심 규칙은 뒤에 붙는 interest로 구분한다.
RULES = "slots-4"

POPULAR_DAYS = 7
POPULAR_SIZE = 500
POPULAR_PER_AUTHOR = 5
POPULAR_TTL = 60
FOLLOWING_SIZE = 100
# 7일 안의 인기 글은 적어서 다 보면 남는 것이 없다. 관심 태그의 인기 글은 오래된 것도 후보로 쓴다.
TASTE_SIZE = 200
TASTE_AGE_HOURS = 24  # 관심 태그의 글은 오래됐어도 하루 지난 글로 친다. 새 인기 글과 섞이는 정도다.
DISCOVERY_DRAWS = 400
TASTE_TAGS = 10  # 관심 자리는 점수가 높은 태그만 쓴다. 낮은 것은 우연히 걸린 태그가 많다.
TASTE_NEW_PER_TAG = 50  # 글이 많은 태그가 후보를 다 차지하지 않게 태그마다 같은 수를 읽는다.
RELATED_NEW_PER_TAG = 20  # 이어진 태그는 모자란 자리만 채우므로 적게 읽는다.
HALF_LIFE_HOURS = 72
AUTHOR_DECAY = 0.5
AUTHOR_FLOOR = 0.25
# 적게 본 글의 체류 시간은 믿기 어려워 점수에 쓰지 않는다. 50번은 하루 집계와 같은 기준이다.
DWELL_EXPOSURES = 50
DWELL_VIEWERS = 20


class Candidate(NamedTuple):
    id: int
    author_id: int | None
    score: float


class Listing(NamedTuple):
    """한 번 만든 추천 목록의 정보. 다음 쪽도 같은 목록이라 커서에 담아 이어 간다."""

    request_id: str
    version: str
    position: int  # 이 쪽 첫 글의 순서. 1부터
    sources: str  # 남은 글마다 실제로 꺼낸 후보(P, F, D, S)


class Recommended(NamedTuple):
    page: PostPage
    # 내보낸 기록(feed.served). 이 기능보다 먼저 받은 커서이거나 내보낸 글이 없으면 None
    served: dict[str, Any] | None


def author_multiplier(k: int) -> float:
    """같은 작성자의 k번째(0부터) 글에 곱하는 값."""
    return (1 - AUTHOR_FLOOR) * AUTHOR_DECAY**k + AUTHOR_FLOOR


def _score(likes: int, comments: int, created_at: datetime, now: datetime) -> float:
    hours = max(0.0, (now - created_at).total_seconds() / 3600)
    return (1 + math.log1p(likes + 3 * comments)) * 0.5 ** (hours / HALF_LIFE_HOURS)


_COLUMNS = (Post.id, Post.author_id, Post.like_count, Post.comment_count, Post.created_at)


def _candidates(rows) -> list[Candidate]:
    now = utcnow()
    return [
        Candidate(r.id, r.author_id, _score(r.like_count, r.comment_count, r.created_at, now))
        for r in rows
    ]


class PopularCache:
    """모든 사용자가 같이 쓰는 인기 글 후보. 서버 프로세스마다 60초에 한 번만 DB를 읽는다."""

    def __init__(self) -> None:
        self._lock = Lock()
        self.clear()

    def clear(self) -> None:
        self._items: list[Candidate] = []
        self.dwell: dict[int, float] = {}
        self._expires = 0.0

    def get(self, db: Session) -> list[Candidate]:
        with self._lock:
            if time.monotonic() >= self._expires:
                self.dwell = _dwell_multipliers(db)
                self._items = _load_popular(db, self.dwell)
                self._expires = time.monotonic() + POPULAR_TTL
            return self._items


popular_cache = PopularCache()


# 하루 중앙값은 노출 수만큼 무게를 두어 평균한다. 회원 수는 날마다 겹치므로 더하지 않는다.
_DWELL = text(
    """SELECT post_id, SUM(grade_skip) / (1.0 * SUM(exposures)) AS skipped,
    SUM(normalized_p50 * exposures)
        / SUM(CASE WHEN normalized_p50 IS NOT NULL THEN exposures END) AS dwell
    FROM tmi_admin.post_dwell_daily
    WHERE stat_date >= :since
    GROUP BY post_id
    HAVING SUM(exposures) >= :exposures AND MAX(viewers) >= :viewers"""
)


def _places(values: Iterable[float]) -> dict[float, float]:
    """값마다 전체에서 몇 번째인지를 -1(가장 낮음)~1(가장 높음)로 바꾼다. 가운데와 같은 값은 0."""
    ordered = sorted(values)
    return {
        value: (bisect_left(ordered, value) + bisect_right(ordered, value)) / len(ordered) - 1
        for value in ordered
    }


def _dwell_multipliers(db: Session) -> dict[int, float]:
    """체류 시간이 길고 덜 건너뛴 글은 올리고 반대는 내린다. 값이 없는 글은 넣지 않는다.

    값의 크기가 아니라 글끼리의 순서만 쓴다. 튀는 값 하나가 점수를 크게 바꾸지 못한다.
    집계를 읽지 못해도 추천은 반응 수만으로 계속 나와야 한다.
    """
    weight = settings.feed_dwell_percent / 100
    if not weight:
        return {}
    try:
        rows = db.execute(
            _DWELL,
            {
                "since": (utcnow() - timedelta(days=POPULAR_DAYS)).date().isoformat(),
                "exposures": DWELL_EXPOSURES,
                "viewers": DWELL_VIEWERS,
            },
        ).all()
    except SQLAlchemyError as error:
        logger.warning("체류 시간 집계를 읽지 못해 반응 수만 씁니다: %s", type(error).__name__)
        return {}
    skipped = _places(row.skipped for row in rows)
    dwell = _places(row.dwell for row in rows if row.dwell is not None)
    # 동영상은 예상 소비 시간이 없어 건너뜀만 본다.
    return {
        row.post_id: 1
        + weight
        * (
            -skipped[row.skipped]
            if row.dwell is None
            else (dwell[row.dwell] - skipped[row.skipped]) / 2
        )
        for row in rows
    }


def _load_popular(db: Session, dwell: dict[int, float]) -> list[Candidate]:
    rows = db.execute(
        select(*_COLUMNS)
        .where(
            Post.status == "active",
            Post.created_at >= utcnow() - timedelta(days=POPULAR_DAYS),
            or_(Post.like_count > 0, Post.comment_count > 0),
        )
        .order_by((Post.like_count + 3 * Post.comment_count).desc(), Post.id.desc())
        .limit(POPULAR_SIZE)
    )
    items = _candidates(rows)
    items = [item._replace(score=item.score * dwell.get(item.id, 1)) for item in items]
    picked, per_author = [], Counter()
    for item in sorted(items, key=lambda c: -c.score):
        if per_author[item.author_id] < POPULAR_PER_AUTHOR:
            per_author[item.author_id] += 1
            picked.append(item)
    return picked


def _following(db: Session, viewer: User | None) -> list[Candidate]:
    if viewer is None:
        return []
    followees = list(db.scalars(select(Follow.followee_id).where(Follow.follower_id == viewer.id)))
    if not followees:
        return []
    return _candidates(
        db.execute(
            select(*_COLUMNS)
            .where(Post.status == "active", Post.author_id.in_(followees))
            .order_by(Post.created_at.desc(), Post.id.desc())
            .limit(FOLLOWING_SIZE)
        )
    )


def _from_followees(viewer: User, hidden: set[int]):
    """내가 팔로우한 회원의 리포스트만 남기는 조건. 차단 관계와 탈퇴·정지된 회원은 뺀다."""
    # 정지 기간이 지난 회원은 활성으로 본다(User.is_suspended와 같다).
    allowed = or_(
        User.status == "active",
        and_(User.status == "suspended", User.suspended_until <= utcnow()),
    )
    return (
        Repost.user_id.in_(select(Follow.followee_id).where(Follow.follower_id == viewer.id)),
        Repost.user_id.in_(select(User.id).where(allowed)),
        Repost.user_id.not_in(hidden),
    )


def _reposted(db: Session, viewer: User | None, hidden: set[int]) -> list[Candidate]:
    """팔로우한 회원이 리포스트한 글. 새로움은 가장 최근에 리포스트한 시각으로 센다."""
    if viewer is None:
        return []
    reposted_at = func.max(Repost.created_at).label("reposted_at")
    newest = (
        select(Repost.post_id, reposted_at)
        .join(Post, Post.id == Repost.post_id)
        .where(
            *_from_followees(viewer, hidden),
            Post.status == "active",
            Post.author_id.not_in(hidden | {viewer.id}),
        )
        .group_by(Repost.post_id)
        .order_by(reposted_at.desc(), Repost.post_id.desc())
        .limit(FOLLOWING_SIZE)
        .subquery()
    )
    return _candidates(
        db.execute(
            select(*_COLUMNS[:-1], newest.c.reposted_at.label("created_at")).join(
                newest, newest.c.post_id == Post.id
            )
        )
    )


def _reposters(
    db: Session, viewer: User | None, hidden: set[int], ids: list[int]
) -> dict[int, UserSummary]:
    """글마다 가장 최근에 리포스트한, 내가 팔로우한 회원."""
    if viewer is None or not ids:
        return {}
    rows = db.execute(
        select(Repost.post_id, User)
        .join(User, User.id == Repost.user_id)
        .where(Repost.post_id.in_(ids), *_from_followees(viewer, hidden))
        .order_by(Repost.created_at, Repost.user_id)
    )
    latest = {post_id: user for post_id, user in rows}
    return {post_id: summary(user) for post_id, user in latest.items()}


def _popular_in_my_tags(db: Session, taste: interest.Taste) -> list[Candidate]:
    """평소보다 관심 있게 본 태그의 글 가운데 반응이 많고 아직 보지 않은 글."""
    tags = [tag for tag, score in taste.tags.items() if score > 0]
    if not tags:
        return []
    rows = db.execute(
        select(*_COLUMNS)
        .where(
            Post.status == "active",
            Post.id.in_(select(PostHashtag.post_id).where(PostHashtag.hashtag_id.in_(tags))),
            Post.id.not_in(taste.seen),
            or_(Post.like_count > 0, Post.comment_count > 0),
        )
        .order_by((Post.like_count + 3 * Post.comment_count).desc(), Post.id.desc())
        .limit(TASTE_SIZE)
    )
    now, oldest = utcnow(), timedelta(hours=TASTE_AGE_HOURS)
    return [
        Candidate(
            r.id,
            r.author_id,
            _score(r.like_count, r.comment_count, max(r.created_at, now - oldest), now),
        )
        for r in rows
    ]


def _taste_tags(db: Session, taste: interest.Taste) -> tuple[list[int], list[int]]:
    """점수가 높은 관심 태그와, 그 태그와 자주 함께 달리는 태그. 관심 없다고 나온 태그는 뺀다."""
    liked = [tag for tag, score in taste.tags.items() if score > 0]
    tags = sorted(liked, key=taste.tags.get, reverse=True)[:TASTE_TAGS]
    if not tags:
        return [], []
    related = related_tags.get(db)
    near = {tag for mine in tags for tag in related.get(mine, ()) if taste.tags.get(tag, 1) > 0}
    return tags, sorted(near - set(tags))


def _new_in_tags(db: Session, tags: list[int], seen: set[int], size: int) -> list[Candidate]:
    """태그마다 아직 보지 않은 최근 글을 같은 수만큼. 반응 없는 글이 먼저다."""
    if not tags:
        return []
    newest = func.row_number().over(
        partition_by=PostHashtag.hashtag_id, order_by=PostHashtag.post_id.desc()
    )
    ranked = (
        select(PostHashtag.post_id, newest.label("place"))
        .where(PostHashtag.hashtag_id.in_(tags), PostHashtag.post_id.not_in(seen))
        .subquery()
    )
    picked = select(ranked.c.post_id).where(ranked.c.place <= size)
    return _unknown_first(
        db.execute(select(*_COLUMNS).where(Post.id.in_(picked), Post.status == "active"))
    )


def _unknown_first(rows) -> list[Candidate]:
    return [
        Candidate(r.id, r.author_id, 2.0 if r.like_count == r.comment_count == 0 else 1.0)
        for r in rows
    ]


def _discovery(db: Session, rng: random.Random) -> list[Candidate]:
    """글 번호를 무작위로 골라 기본 키로 읽는다. ORDER BY RAND()는 표 전체를 정렬해서 쓰지 않는다.

    작성 시각을 따지지 않아 최신순에서 밀린 글(이관한 글 등)도 나온다. 반응 없는 글이 먼저다.
    """
    low, high = db.execute(select(func.min(Post.id), func.max(Post.id))).one()
    if low is None:
        return []
    ids = rng.sample(range(low, high + 1), min(DISCOVERY_DRAWS, high - low + 1))
    return _unknown_first(
        db.execute(select(*_COLUMNS).where(Post.id.in_(ids), Post.status == "active"))
    )


def _shuffle(items: list[Candidate], rng: random.Random) -> list[int]:
    """점수에 무작위 값을 곱해 섞은 뒤 같은 작성자의 두 번째 글부터 낮춘다. 앞에 쓸 것이 맨 뒤다."""
    mixed = sorted(
        (Candidate(c.id, c.author_id, c.score * rng.uniform(0.5, 1.0)) for c in items),
        key=lambda c: -c.score,
    )
    seen: Counter = Counter()
    ranked = []
    for item in mixed:
        ranked.append((item.score * author_multiplier(seen[item.author_id]), item.id))
        seen[item.author_id] += 1
    return [post_id for _, post_id in sorted(ranked)]


def _show_first(pool: list[int], tags: dict[int, set[int]], shown: frozenset[int]) -> None:
    """화면의 "내 관심 태그"가 달린 글 가운데 가장 먼저 쓸 것을 맨 앞(목록의 끝)으로 옮긴다."""
    for at in range(len(pool) - 1, -1, -1):
        if not shown.isdisjoint(tags.get(pool[at], ())):
            pool.append(pool.pop(at))
            return


def _take(pool: list[int], used: dict[int, str], tags: dict[int, set[int]], avoid: set[int]):
    """맨 뒤부터 보아 피할 태그가 없는 첫 글을 꺼낸다. 없으면 None."""
    while pool and pool[-1] in used:
        pool.pop()
    for at in range(len(pool) - 1, -1, -1):
        if pool[at] not in used and avoid.isdisjoint(tags.get(pool[at], ())):
            return pool.pop(at)
    return None


def arrange(
    pools: dict[str, list[int]],
    size: int = MAX_CURSOR_IDS,
    tags: dict[int, set[int]] | None = None,
) -> dict[int, str]:
    """자리 순서대로 후보를 꺼낸다. 여러 후보에 겹친 글은 한 번만 쓴다.

    값은 자리의 이름이 아니라 실제로 꺼낸 후보다. 후보가 모자라면 둘이 다르다.
    tags는 글마다 달린 관심 태그다. 한 태그로 쏠리는 글은 미루고, 다른 글이 없을 때만 쓴다.
    """
    tags = tags or {}
    order: dict[int, str] = {}
    recent: deque[set[int]] = deque(maxlen=len(SLOTS) - 1)
    while len(order) < size:
        counts = Counter(tag for shown in recent for tag in shown)
        avoid = {tag for tag, count in counts.items() if count >= SAME_TAG_LIMIT}
        if recent:
            avoid |= recent[-1]
        names = FALLBACK[SLOTS[len(order) % len(SLOTS)]]
        tries = [(n, avoid) for n in names] + [(n, set()) for n in names if avoid]
        # 다른 글이 하나도 없으면 어느 자리든 리포스트를 쓴다. 목록이 비거나 일찍 끝나지 않게 한다.
        for name, skip in [*tries, ("S", set())]:
            post_id = _take(pools.get(name, []), order, tags, skip)
            if post_id is not None:
                # 관심 태그에서 찾은 새 글도 기록에는 발굴로 남긴다.
                order[post_id] = "D" if name in "TR" else name
                recent.append(tags.get(post_id, set()))
                break
        else:
            break
    return order


def _listing(cursor: str, count: int) -> Listing | None:
    """커서에 담긴 목록 정보. 없거나 틀리면 기록만 하지 않고 피드는 그대로 준다."""
    extra = decode_extra(cursor)
    request_id, version = extra.get("r"), extra.get("v")
    position, sources = extra.get("n"), extra.get("s")
    if (
        not isinstance(request_id, str)
        or not isinstance(version, str)
        or not re.fullmatch(r"[a-z0-9./-]{1,40}", version)
        or type(position) is not int
        or not 0 < position <= MAX_CURSOR_IDS
        or not isinstance(sources, str)
        or len(sources) != count
        or not set(sources) <= SOURCES.keys()
    ):
        return None
    try:
        return Listing(str(uuid.UUID(request_id)), version, position, sources)
    except ValueError:
        return None


def _page(
    db: Session,
    ids: list[int],
    listing: Listing | None,
    viewer: User | None,
    hidden: set[int],
    unwanted: set[int],
    limit: int,
) -> Recommended:
    page = ranked_page(db, ids, viewer, hidden, limit)
    # 목록을 받은 뒤 다른 화면에서 관심 없음을 눌렀을 수 있다.
    page.items = [item for item in page.items if item.id not in unwanted]
    reposters = _reposters(db, viewer, hidden, [item.id for item in page.items])
    for item in page.items:
        item.reposted_by = reposters.get(item.id)
    if listing is None:
        return Recommended(page, None)
    request_id, version, position, sources = listing
    source_of = dict(zip(ids[:limit], sources, strict=False))
    # 리포스트 때문에 나온 글은 그 사이 리포스트를 취소했으면 나올 까닭이 없다.
    page.items = [i for i in page.items if source_of[i.id] != "S" or i.reposted_by]
    # 그 사이 지워지거나 숨은 글은 빠진다. 화면에 보이는 순서대로 센다.
    shown = [item.id for item in page.items]
    page.next_cursor = encode_ids(
        ids[limit:],
        {"r": request_id, "v": version, "n": position + len(shown), "s": sources[limit:]},
    )
    if not shown:
        return Recommended(page, None)
    return Recommended(
        page,
        {
            "user_id": viewer.id if viewer else None,
            "feed_request_id": request_id,
            "ranker_version": version,
            "first_position": position,
            "post_ids": shown,
            "candidate_sources": [SOURCES[source_of[post_id]] for post_id in shown],
        },
    )


def log_served(db: Session, served: dict[str, Any]) -> None:
    """무엇을 왜 내보냈는지 남긴다. 기록하지 못해도 피드는 나가야 한다.

    log_event()가 커밋하므로 DB를 읽는 일을 모두 끝낸 뒤 부른다.
    """
    try:
        log_event("feed.served", "feed", served["user_id"] or 0, served, db=db)
    except SQLAlchemyError as error:
        db.rollback()
        logger.error("추천 기록을 남기지 못함: %s", type(error).__name__)


def recommended(
    db: Session,
    viewer: User | None,
    limit: int,
    cursor: str | None,
    rng: random.Random | None = None,
) -> Recommended:
    mine = viewer.id if viewer else None
    hidden = blocked_user_ids(db, mine)
    unwanted = hidden_post_ids(db, mine)
    if cursor:
        ids = decode_ids(cursor)
        return _page(db, ids, _listing(cursor, len(ids)), viewer, hidden, unwanted, limit)
    rng = rng or random.Random()
    taste = interest.load(db, viewer)
    tags, near = _taste_tags(db, taste)
    popular = popular_cache.get(db)
    shared = {c.id for c in popular}
    following = _following(db, viewer)
    followed = {c.id for c in following}
    reposts = {c.id: c for c in _reposted(db, viewer, hidden)}
    pools = {
        "P": popular + [c for c in _popular_in_my_tags(db, taste) if c.id not in shared],
        # 리포스트도 된 글은 리포스트한 시각으로 새로움을 센다.
        "F": [reposts.get(c.id, c) for c in following],
        "D": _discovery(db, rng),
        "T": _new_in_tags(db, tags, taste.seen, TASTE_NEW_PER_TAG),
        "R": _new_in_tags(db, near, taste.seen, RELATED_NEW_PER_TAG),
        "S": [c for c in reposts.values() if c.id not in followed],
    }
    # 인기 후보는 모든 회원이 같이 쓰므로 회원마다 다른 값은 여기서 곱한다.
    authors = {c.id: c.author_id for items in pools.values() for c in items}
    # 이어진 태그는 점수 없이(0) 넣는다. 글의 점수는 그대로 두고 쏠림만 센다.
    taste = taste._replace(tags=dict.fromkeys(near, 0.0) | taste.tags)
    tagged = interest.tags_of(db, taste, authors)
    liked = interest.multipliers(taste, authors, tagged)
    # 관심 없는 태그는 점수로 이미 내려가므로 쏠림을 세지 않는다.
    mine_tags = {
        post_id: {tag for tag in found if taste.tags[tag] > 0 or tag in near}
        for post_id, found in tagged.items()
    }
    # 팔로우와 발굴 자리에도 다른 회원들이 본 시간을 쓴다. 인기 자리는 목록을 만들 때 이미 곱했다.
    dwell = popular_cache.dwell
    pools = {
        name: [
            c._replace(
                score=c.score * liked.get(c.id, 1) * (1 if c.id in shared else dwell.get(c.id, 1))
            )
            for c in items
            if c.author_id not in hidden
            and c.id not in unwanted
            and (mine is None or c.author_id != mine)
        ]
        for name, items in pools.items()
    }

    def ordered(size: int, seen: bool) -> dict[int, str]:
        chosen = {
            name: _shuffle([c for c in items if (c.id in taste.seen) is seen], rng)
            for name, items in pools.items()
        }
        if not seen:
            _show_first(chosen["T"], mine_tags, taste.shown)
        return arrange(chosen, size, mine_tags)

    # 이미 본 글은 지우지 않고, 보지 않은 글을 다 쓴 뒤에 놓는다.
    order = ordered(MAX_CURSOR_IDS, seen=False)
    order |= ordered(MAX_CURSOR_IDS - len(order), seen=True)
    version = f"{RULES}/dwell-{settings.feed_dwell_percent}"
    if settings.feed_interest_percent:
        version += f"/interest-{settings.feed_interest_percent}"
    listing = Listing(str(uuid.uuid4()), version, 1, "".join(order.values()))
    return _page(db, list(order), listing, viewer, hidden, unwanted, limit)
