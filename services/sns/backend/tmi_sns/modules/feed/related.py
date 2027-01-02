"""함께 달린 태그. 관심 태그의 글이 모자랄 때 이어진 태그(고양이와 반려동물)의 글을 찾는 데 쓴다.

글에 달린 태그만 보고 구한다. 새 표를 두지 않고 서버 프로세스마다 한 시간에 한 번 계산해 둔다.
"""

import logging
import time
from threading import Lock

from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, aliased

from tmi_sns.modules.feed.interest import SOURCE_TAG
from tmi_sns.modules.posts.models import Hashtag, Post, PostHashtag

logger = logging.getLogger(__name__)

TTL = 3600
# 한 사람이 늘 같이 붙이는 태그 묶음에 흔들리지 않도록 글이 아니라 글쓴이를 센다.
MIN_AUTHORS = 3
MIN_CLOSE = 0.1  # 함께 쓴 글쓴이 수 / 두 태그를 쓴 글쓴이 수의 기하평균
COMMON = 0.01  # 글 100개 가운데 하나보다 흔한 태그("일상" 등)는 주제를 말해 주지 않는다.
KEPT = 6  # 태그 하나에 가까운 것부터 이만큼


class RelatedTags:
    def __init__(self) -> None:
        self._lock = Lock()
        self.clear()

    def clear(self) -> None:
        self._items: dict[int, list[int]] = {}
        self._expires = 0.0

    def get(self, db: Session) -> dict[int, list[int]]:
        """태그 → 이어진 태그. 가까운 것부터. 계산하지 못하면 지난번 것을 쓴다."""
        with self._lock:
            if time.monotonic() >= self._expires:
                try:
                    self._items = _load(db)
                except SQLAlchemyError as error:
                    logger.warning("이어진 태그를 구하지 못했습니다: %s", type(error).__name__)
                self._expires = time.monotonic() + TTL
            return self._items


related_tags = RelatedTags()


def _load(db: Session) -> dict[int, list[int]]:
    authors = func.count(Post.author_id.distinct())
    used = {
        tag: (posts, people)
        for tag, posts, people in db.execute(
            select(PostHashtag.hashtag_id, func.count(), authors)
            .join(Post, Post.id == PostHashtag.post_id)
            .join(Hashtag, Hashtag.id == PostHashtag.hashtag_id)
            .where(Post.status == "active", Hashtag.name != SOURCE_TAG)
            .group_by(PostHashtag.hashtag_id)
            .having(authors >= MIN_AUTHORS)
        )
    }
    total = db.scalar(select(func.count()).select_from(Post).where(Post.status == "active"))
    other = aliased(PostHashtag)
    pairs = db.execute(
        select(PostHashtag.hashtag_id, other.hashtag_id, authors)
        .join(other, other.post_id == PostHashtag.post_id)
        .join(Post, Post.id == PostHashtag.post_id)
        .where(Post.status == "active", other.hashtag_id != PostHashtag.hashtag_id)
        .group_by(PostHashtag.hashtag_id, other.hashtag_id)
        .having(authors >= MIN_AUTHORS)
    )
    found: dict[int, list[tuple[float, int]]] = {}
    for tag, near, both in pairs:
        if tag not in used or near not in used or used[near][0] > total * COMMON:
            continue
        close = both / (used[tag][1] * used[near][1]) ** 0.5
        if close >= MIN_CLOSE:
            found.setdefault(tag, []).append((close, near))
    return {
        tag: [near for _, near in sorted(items, reverse=True)[:KEPT]]
        for tag, items in found.items()
    }
