"""회원의 지금 관심도(#429). 스트리밍 작업(user_interest_live)이 골드로 만든 표를 읽기만 한다.

표를 읽지 못해도 추천 피드와 홈 화면은 지금처럼 나와야 한다.
"""

import logging
import math
from collections.abc import Iterable
from datetime import timedelta
from typing import NamedTuple

from sqlalchemy import func, select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from tmi_sns.core.config import settings
from tmi_sns.db.base import utcnow
from tmi_sns.modules.accounts.models import User
from tmi_sns.modules.posts.models import Hashtag, Post, PostHashtag
from tmi_sns.modules.posts.service import public_posts
from tmi_sns.modules.social.service import blocked_user_ids

logger = logging.getLogger(__name__)

# 400개 가운데 하나보다 흔한 태그("일상" 등)는 취향을 덜 말해 주므로 흔할수록 약하게 쓴다.
RARE = 400
MIN_INTERESTED = 2  # 한 번만 관심을 보인 태그는 우연일 수 있어 화면에 내보이지 않는다.
# 내가 쓴 글의 태그도 관심으로 본다. 점수는 보고 반응해서 생긴 점수 가운데 가장 높은 것과 같다.
# 고정한 값이면 점수의 크기가 바뀔 때 쓴 글만 남거나 묻힌다. 이 값은 그런 점수가 없을 때만 쓴다.
WROTE_SCORE = 0.25
WROTE_DAYS = 28  # 관심을 세는 기간과 같다.
SHOWN_TAGS = 5  # 추천 화면의 "내 관심 태그"는 앞에서부터 이만큼 보인다.
WROTE_TAGS = 20  # 최근에 쓴 것부터. 스트리밍 작업이 회원마다 두는 태그 수와 같다.
SOURCE_TAG = "aihub한국어sns5000"  # 주제가 아니라 글을 가져온 곳을 적은 태그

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
    shown: frozenset[int] = frozenset()  # 화면의 "내 관심 태그"에 보이는 태그


def load(db: Session, viewer: User | None) -> Taste:
    """추천에 쓸 관심도. 쓰지 않는 설정이거나 비회원이면 읽지 않고 비워서 준다."""
    taste = Taste({}, {}, set())
    if not settings.feed_interest_percent or viewer is None:
        return taste
    rows, written = _rows(db, viewer.id), _written_tags(db, viewer)
    for row in rows:
        if row.interest_type == "post":
            taste.seen.add(row.interest_id)
        else:
            found = taste.authors if row.interest_type == "author" else taste.tags
            found[row.interest_id] = float(row.score)
    _add_written(taste.tags, written)
    _weaken_common_tags(db, taste.tags)
    return taste._replace(shown=frozenset(_liked(rows, written)[:SHOWN_TAGS]))


def _written_tags(db: Session, viewer: User) -> list[int]:
    """최근에 쓴 글의 태그. 최근 글부터."""
    if not settings.feed_interest_percent:
        return []
    found = db.scalars(
        select(PostHashtag.hashtag_id)
        .join(Post, Post.id == PostHashtag.post_id)
        .join(Hashtag, Hashtag.id == PostHashtag.hashtag_id)
        .where(
            Post.author_id == viewer.id,
            Post.status == "active",
            Post.created_at >= utcnow() - timedelta(days=WROTE_DAYS),
            Hashtag.name != SOURCE_TAG,
        )
        .order_by(Post.created_at.desc(), Post.id.desc(), PostHashtag.position)
        .limit(WROTE_TAGS)
    )
    return list(found)


def _add_written(tags: dict[int, float], written: list[int]) -> None:
    """쓴 글의 태그를 더한다. 남의 글을 보며 관심이 낮다고 나온 태그는 그대로 둔다."""
    wrote = max((score for score in tags.values() if score > 0), default=WROTE_SCORE)
    for tag in written:
        if tags.get(tag, 0) >= 0:
            tags[tag] = wrote


def _weaken_common_tags(db: Session, tags: dict[int, float]) -> None:
    liked = [tag for tag, score in tags.items() if score > 0]
    if not liked:
        return
    total = db.scalar(select(func.max(Post.id)))  # 글 수를 세지 않고 마지막 번호로 어림한다.
    counts = db.execute(
        select(PostHashtag.hashtag_id, func.count())
        .where(PostHashtag.hashtag_id.in_(liked))
        .group_by(PostHashtag.hashtag_id)
    )
    for tag, count in counts:
        tags[tag] *= min(1.0, math.log(total / count) / math.log(RARE))


def tags_of(db: Session, taste: Taste, posts: Iterable[int]) -> dict[int, set[int]]:
    """글마다 달린 태그 가운데 관심도를 아는 것."""
    found: dict[int, set[int]] = {}
    if taste.tags and posts:
        for post_id, tag in db.execute(
            select(PostHashtag.post_id, PostHashtag.hashtag_id).where(
                PostHashtag.post_id.in_(posts), PostHashtag.hashtag_id.in_(taste.tags)
            )
        ):
            found.setdefault(post_id, set()).add(tag)
    return found


def multipliers(
    taste: Taste, posts: dict[int, int | None], tagged: dict[int, set[int]]
) -> dict[int, float]:
    """글마다 점수에 곱할 값. posts는 글 → 글쓴이이고, 관심을 모르는 글은 넣지 않는다.

    글쓴이와 태그의 관심도 가운데 평소와 가장 많이 다른 값 하나만 쓴다.
    """
    found = {
        post_id: [taste.authors[author]]
        for post_id, author in posts.items()
        if author in taste.authors
    }
    for post_id, tags in tagged.items():
        found.setdefault(post_id, []).extend(taste.tags[tag] for tag in tags)
    weight = settings.feed_interest_percent / 100
    return {post_id: 1 + weight * max(values, key=abs) for post_id, values in found.items()}


def _liked(rows: list, written: list[int]) -> list[int]:
    """화면에 내보이는 관심 태그. 관심 있게 보았거나 직접 쓴 것을 높은 순으로."""
    tags = {
        row.interest_id: float(row.score)
        for row in rows
        if row.interest_type == "tag" and (row.score < 0 or row.interested_count >= MIN_INTERESTED)
    }
    _add_written(tags, written)
    return sorted((tag for tag in tags if tags[tag] > 0), key=lambda tag: (-tags[tag], tag))


def my_tags(db: Session, viewer: User) -> list[str]:
    """화면에 내보이는 관심 태그 가운데 볼 수 있는 글이 있고 반려 전인 것만."""
    liked = _liked(_rows(db, viewer.id), _written_tags(db, viewer))
    if not liked:
        return []
    visible = (
        public_posts(viewer, blocked_user_ids(db, viewer.id))
        .join(PostHashtag)
        .where(PostHashtag.hashtag_id == Hashtag.id)
    )
    found = db.execute(
        select(Hashtag.id, Hashtag.name).where(
            Hashtag.id.in_(liked), Hashtag.review_status != "rejected", visible.exists()
        )
    )
    return [name for _, name in sorted(found, key=lambda tag: liked.index(tag.id))]
