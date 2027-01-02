"""관심사 광고 실험: 남보다 자주 좋아요한 주제의 광고를 가장 먼저 낸다.

지금 규칙은 30일 안에 한 번만 좋아해도 일치라서, 글을 많이 보는 회원은 대상 광고의 절반이 맞다고
나온다. 여기서는 회원의 좋아요 가운데 그 주제의 비율을 모든 회원의 비율과 견줘 높은 것을 고른다.
고르지 않은 광고의 순서는 지금 규칙과 같다.
"""

import hashlib
import time
from datetime import datetime
from threading import Lock

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from tmi_sns.core.config import settings
from tmi_sns.modules.posts.models import Post, PostHashtag, PostLike

EXPERIMENT = "ad-like-ratio"
MOST = 5  # 회원마다 앞에 둘 주제 수
# 좋아요가 적은 회원의 우연을 누른다. 모두와 똑같이 누른 글이 2개 더 있는 것처럼 센다.
PRIOR = 2
USUAL_TTL = 3600

Tags = frozenset[int]


def in_trial(user_id: int) -> bool:
    """새 규칙을 쓰는 회원인가. 같은 회원은 늘 같은 쪽이다(기획서 BA04)."""
    digest = hashlib.sha256(f"{user_id}:{EXPERIMENT}".encode()).hexdigest()
    return int(digest[:8], 16) % 100 < settings.ad_like_ratio_percent


class UsualShares:
    """모든 회원의 좋아요 가운데 주제마다의 비율. 천천히 바뀌므로 한 시간 보관한다."""

    def __init__(self) -> None:
        self._lock = Lock()
        self.clear()

    def clear(self) -> None:
        self._shares: dict[Tags, float] = {}
        self._expires = 0.0

    def get(self, db: Session, topics: set[Tags]) -> dict[Tags, float]:
        with self._lock:
            if time.monotonic() >= self._expires:
                self._shares = {}
                self._expires = time.monotonic() + USUAL_TTL
            missing = topics - self._shares.keys()
            if missing:
                total = max(1, int(db.scalar(select(func.sum(Post.like_count))) or 0))
                for tags in missing:
                    tagged = select(PostHashtag.post_id).where(PostHashtag.hashtag_id.in_(tags))
                    likes = db.scalar(select(func.sum(Post.like_count)).where(Post.id.in_(tagged)))
                    self._shares[tags] = int(likes or 0) / total
            return {tags: self._shares[tags] for tags in topics}


usual_shares = UsualShares()


def favorites(
    db: Session, user_id: int, topics: set[Tags], since: datetime
) -> tuple[set[int], set[Tags]]:
    """(좋아요한 글에 달린 태그, 남보다 자주 좋아요한 주제). 주제는 많아야 MOST개다."""
    mine = (PostLike.user_id == user_id, PostLike.created_at >= since)
    liked: dict[int, set[int]] = {}
    for post_id, tag in db.execute(
        select(PostHashtag.post_id, PostHashtag.hashtag_id)
        .join(PostLike, PostLike.post_id == PostHashtag.post_id)
        .where(*mine, PostHashtag.hashtag_id.in_(frozenset().union(*topics)))
    ):
        liked.setdefault(post_id, set()).add(tag)
    if not liked:
        return set(), set()
    total = db.scalar(select(func.count()).select_from(PostLike).where(*mine))
    usual = usual_shares.get(db, topics)
    lift = {}
    for tags in topics:
        count = sum(not tags.isdisjoint(found) for found in liked.values())
        if count:
            lift[tags] = (count + PRIOR) / (total * usual[tags] + PRIOR)
    best = sorted((t for t in lift if lift[t] > 1), key=lambda t: (-lift[t], sorted(t)))
    return set().union(*liked.values()), set(best[:MOST])
