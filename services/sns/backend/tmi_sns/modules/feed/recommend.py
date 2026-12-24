"""추천 피드(#157). 인기·팔로우·발굴 후보를 자리에 나눠 담고, 새로 들어올 때마다 다시 섞는다.

참고한 원본, 쓰는 이유, 바꾼 값은 docs/design/recommendation-reference.md에 있다.
"""

import math
import random
import time
from collections import Counter
from datetime import datetime, timedelta
from threading import Lock
from typing import NamedTuple

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from tmi_sns.core.pagination import MAX_CURSOR_IDS, decode_ids
from tmi_sns.db.base import utcnow
from tmi_sns.modules.accounts.models import User
from tmi_sns.modules.posts.models import Post
from tmi_sns.modules.posts.schemas import PostPage
from tmi_sns.modules.posts.service import ranked_page
from tmi_sns.modules.social.models import Follow
from tmi_sns.modules.social.service import blocked_user_ids

# 20자리: 인기(P) 8, 팔로우(F) 6, 발굴(D) 6
SLOTS = "PFDPFDPPFDPFDPPFDPFD"
# 후보가 모자라면 다음 순서로 채운다.
FALLBACK = {"P": "PDF", "F": "FPD", "D": "DPF"}

POPULAR_DAYS = 7
POPULAR_SIZE = 500
POPULAR_PER_AUTHOR = 5
POPULAR_TTL = 60
FOLLOWING_SIZE = 100
DISCOVERY_DRAWS = 400
HALF_LIFE_HOURS = 72
AUTHOR_DECAY = 0.5
AUTHOR_FLOOR = 0.25


class Candidate(NamedTuple):
    id: int
    author_id: int | None
    score: float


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
        self._expires = 0.0

    def get(self, db: Session) -> list[Candidate]:
        with self._lock:
            if time.monotonic() >= self._expires:
                self._items = _load_popular(db)
                self._expires = time.monotonic() + POPULAR_TTL
            return self._items


popular_cache = PopularCache()


def _load_popular(db: Session) -> list[Candidate]:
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
    picked, per_author = [], Counter()
    for item in sorted(_candidates(rows), key=lambda c: -c.score):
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


def arrange(pools: dict[str, list[int]], size: int = MAX_CURSOR_IDS) -> list[int]:
    """자리 순서대로 후보를 꺼낸다. 여러 후보에 겹친 글은 한 번만 쓴다."""
    order: list[int] = []
    used: set[int] = set()
    while len(order) < size:
        for name in FALLBACK[SLOTS[len(order) % len(SLOTS)]]:
            pool = pools[name]
            while pool and pool[-1] in used:
                pool.pop()
            if pool:
                used.add(pool[-1])
                order.append(pool.pop())
                break
        else:
            break
    return order


def recommended(
    db: Session,
    viewer: User | None,
    limit: int,
    cursor: str | None,
    rng: random.Random | None = None,
) -> PostPage:
    hidden = blocked_user_ids(db, viewer.id if viewer else None)
    if cursor:
        return ranked_page(db, decode_ids(cursor), viewer, hidden, limit)
    rng = rng or random.Random()
    mine = viewer.id if viewer else None
    pools = {
        "P": popular_cache.get(db),
        "F": _following(db, viewer),
        "D": _discovery(db, rng),
    }
    order = arrange(
        {
            name: _shuffle(
                [
                    c
                    for c in items
                    if c.author_id not in hidden and (mine is None or c.author_id != mine)
                ],
                rng,
            )
            for name, items in pools.items()
        }
    )
    return ranked_page(db, order, viewer, hidden, limit)
