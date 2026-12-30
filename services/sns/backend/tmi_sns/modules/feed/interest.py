"""회원의 지금 관심도(#429). 스트리밍 작업(user_interest_live)이 골드로 만든 표를 읽기만 한다.

표를 읽지 못해도 추천 피드와 홈 화면은 지금처럼 나와야 한다.
"""

import logging
from typing import NamedTuple

from sqlalchemy import select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from tmi_sns.core.config import settings
from tmi_sns.modules.accounts.models import User
from tmi_sns.modules.posts.models import Hashtag, PostHashtag
from tmi_sns.modules.posts.service import public_posts
from tmi_sns.modules.social.service import blocked_user_ids

logger = logging.getLogger(__name__)

SHOWN_TAGS = 5
MIN_INTERESTED = 2  # 한 번만 관심을 보인 태그는 우연일 수 있어 화면에 내보이지 않는다.

_SCORES = text(
    """SELECT interest_type, interest_id, interested_count, score
    FROM tmi_admin.user_interest_scores WHERE user_id = :user"""
)


def _rows(db: Session, user_id: int) -> list:
    try:
        return list(db.execute(_SCORES, {"user": user_id}))
    except SQLAlchemyError as error:
        logger.warning("회원의 관심도를 읽지 못해 쓰지 않습니다: %s", type(error).__name__)
        return []


class Taste(NamedTuple):
    """회원 한 명의 관심도와 최근에 이미 본 글."""

    authors: dict[int, float]
    tags: dict[int, float]
    seen: set[int]


def load(db: Session, viewer: User | None) -> Taste:
    """추천에 쓸 관심도. 쓰지 않는 설정이거나 비회원이면 읽지 않고 비워서 준다."""
    taste = Taste({}, {}, set())
    if not settings.feed_interest_percent or viewer is None:
        return taste
    for row in _rows(db, viewer.id):
        if row.interest_type == "post":
            taste.seen.add(row.interest_id)
        else:
            found = taste.authors if row.interest_type == "author" else taste.tags
            found[row.interest_id] = float(row.score)
    return taste


def multipliers(db: Session, taste: Taste, posts: dict[int, int | None]) -> dict[int, float]:
    """글마다 점수에 곱할 값. posts는 글 → 글쓴이이고, 관심을 모르는 글은 넣지 않는다.

    글쓴이와 태그의 관심도 가운데 평소와 가장 많이 다른 값 하나만 쓴다.
    """
    found = {
        post_id: [taste.authors[author]]
        for post_id, author in posts.items()
        if author in taste.authors
    }
    if taste.tags and posts:
        tagged = db.execute(
            select(PostHashtag.post_id, PostHashtag.hashtag_id).where(
                PostHashtag.post_id.in_(posts), PostHashtag.hashtag_id.in_(taste.tags)
            )
        )
        for post_id, tag in tagged:
            found.setdefault(post_id, []).append(taste.tags[tag])
    weight = settings.feed_interest_percent / 100
    return {post_id: 1 + weight * max(values, key=abs) for post_id, values in found.items()}


def my_tags(db: Session, viewer: User) -> list[str]:
    """평소보다 관심 있게 본 태그를 높은 순으로. 승인됐고 지금 볼 수 있는 글이 있는 것만 준다."""
    liked = {
        row.interest_id: float(row.score)
        for row in _rows(db, viewer.id)
        if row.interest_type == "tag" and row.score > 0 and row.interested_count >= MIN_INTERESTED
    }
    if not liked:
        return []
    visible = (
        public_posts(viewer, blocked_user_ids(db, viewer.id))
        .join(PostHashtag)
        .where(PostHashtag.hashtag_id == Hashtag.id)
    )
    tags = db.execute(
        select(Hashtag.id, Hashtag.name).where(
            Hashtag.id.in_(liked), Hashtag.review_status == "approved", visible.exists()
        )
    )
    return [name for _, name in sorted(tags, key=lambda tag: (-liked[tag.id], tag.id))][:SHOWN_TAGS]
