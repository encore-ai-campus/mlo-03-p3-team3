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
from collections import Counter
from collections.abc import Iterable
from datetime import datetime, timedelta
from threading import Lock
from typing import Any, NamedTuple

from sqlalchemy import func, or_, select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from tmi_sns.common.event_log import log_event
from tmi_sns.core.config import settings
from tmi_sns.core.pagination import MAX_CURSOR_IDS, decode_extra, decode_ids, encode_ids
from tmi_sns.db.base import utcnow
from tmi_sns.modules.accounts.models import User
from tmi_sns.modules.feed import interest
from tmi_sns.modules.posts.hidden import hidden_post_ids
from tmi_sns.modules.posts.models import Post, PostHashtag
from tmi_sns.modules.posts.schemas import PostPage
from tmi_sns.modules.posts.service import ranked_page
from tmi_sns.modules.social.models import Follow
from tmi_sns.modules.social.service import blocked_user_ids

logger = logging.getLogger(__name__)

# 20자리: 인기(P) 8, 팔로우(F) 6, 발굴(D) 6
SLOTS = "PFDPFDPPFDPFDPPFDPFD"
# 후보가 모자라면 다음 순서로 채운다.
FALLBACK = {"P": "PDF", "F": "FPD", "D": "DPF"}
SOURCES = {"P": "popular", "F": "following", "D": "discovery"}
# 자리나 후보를 고르는 규칙을 바꾸면 숫자를 올린다. 기록을 규칙별로 나누는 기준이다.
RULES = "slots-1"

POPULAR_DAYS = 7
POPULAR_SIZE = 500
POPULAR_PER_AUTHOR = 5
POPULAR_TTL = 60
FOLLOWING_SIZE = 100
# 7일 안의 인기 글은 적어서 다 보면 남는 것이 없다. 관심 태그의 인기 글은 오래된 것도 후보로 쓴다.
TASTE_SIZE = 200
TASTE_AGE_HOURS = 24  # 관심 태그의 글은 오래됐어도 하루 지난 글로 친다. 새 인기 글과 섞이는 정도다.
DISCOVERY_DRAWS = 400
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
    sources: str  # 남은 글마다 실제로 꺼낸 후보(P, F, D)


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


def _discovery(db: Session, rng: random.Random) -> list[Candidate]:
    """글 번호를 무작위로 골라 기본 키로 읽는다. ORDER BY RAND()는 표 전체를 정렬해서 쓰지 않는다.

    작성 시각을 따지지 않아 최신순에서 밀린 글(이관한 글 등)도 나온다. 반응 없는 글이 먼저다.
    """
    low, high = db.execute(select(func.min(Post.id), func.max(Post.id))).one()
    if low is None:
        return []
    ids = rng.sample(range(low, high + 1), min(DISCOVERY_DRAWS, high - low + 1))
    rows = db.execute(select(*_COLUMNS).where(Post.id.in_(ids), Post.status == "active"))
    return [
        Candidate(r.id, r.author_id, 2.0 if r.like_count == r.comment_count == 0 else 1.0)
        for r in rows
    ]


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


def arrange(pools: dict[str, list[int]], size: int = MAX_CURSOR_IDS) -> dict[int, str]:
    """자리 순서대로 후보를 꺼낸다. 여러 후보에 겹친 글은 한 번만 쓴다.

    값은 자리의 이름이 아니라 실제로 꺼낸 후보다. 후보가 모자라면 둘이 다르다.
    """
    order: dict[int, str] = {}
    while len(order) < size:
        for name in FALLBACK[SLOTS[len(order) % len(SLOTS)]]:
            pool = pools[name]
            while pool and pool[-1] in order:
                pool.pop()
            if pool:
                order[pool.pop()] = name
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
    if listing is None:
        return Recommended(page, None)
    request_id, version, position, sources = listing
    source_of = dict(zip(ids[:limit], sources, strict=False))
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
    popular = popular_cache.get(db)
    shared = {c.id for c in popular}
    pools = {
        "P": popular + [c for c in _popular_in_my_tags(db, taste) if c.id not in shared],
        "F": _following(db, viewer),
        "D": _discovery(db, rng),
    }
    # 인기 후보는 모든 회원이 같이 쓰므로 회원마다 다른 값은 여기서 곱한다.
    liked = interest.multipliers(
        db, taste, {c.id: c.author_id for items in pools.values() for c in items}
    )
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
        return arrange(chosen, size)

    # 이미 본 글은 지우지 않고, 보지 않은 글을 다 쓴 뒤에 놓는다.
    order = ordered(MAX_CURSOR_IDS, seen=False)
    order |= ordered(MAX_CURSOR_IDS - len(order), seen=True)
    version = f"{RULES}/dwell-{settings.feed_dwell_percent}"
    if settings.feed_interest_percent:
        version += f"/interest-{settings.feed_interest_percent}"
    listing = Listing(str(uuid.uuid4()), version, 1, "".join(order.values()))
    return _page(db, list(order), listing, viewer, hidden, unwanted, limit)
