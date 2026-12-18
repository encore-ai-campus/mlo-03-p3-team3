"""통합 검색·공개 트렌드 조회 (BE-SRCH-01–05).

검색은 처음엔 LIKE로 한다(ERD D-3). 원문 검색어는 저장·로그·이벤트에 남기지 않고,
정규화한 검색어 사전(search_keywords)의 ID만 이벤트에 넣는다.
"""

import re
import time
import unicodedata
import uuid
from datetime import timedelta

from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.common.outbox import write_event
from app.core.errors import AppError, not_found
from app.core.pagination import older_than, split_page
from app.db.base import utcnow
from app.modules.accounts.models import Profile, User
from app.modules.posts.models import Hashtag, Post, PostHashtag
from app.modules.posts.service import page_of, public_posts, to_summaries
from app.modules.posts.tags import normalize_tag
from app.modules.search.models import SearchKeyword
from app.modules.search.schemas import (
    SearchCounts,
    SearchResponse,
    SearchSections,
    Suggestions,
    TagResult,
    TrendTag,
    TrendTagsResponse,
)
from app.modules.social.service import blocked_user_ids, summary

MAX_QUERY_LENGTH = 50
SECTION_SIZE = 5
TREND_TAG_LIMIT = 10
_SPACES = re.compile(r"\s+")


def normalize_query(raw: str) -> str:
    """NFKC·소문자·공백 정리. 1–50자가 아니면 422."""
    normalized = _SPACES.sub(" ", unicodedata.normalize("NFKC", raw)).strip().lower()
    if not normalized or len(normalized) > MAX_QUERY_LENGTH:
        raise AppError(422, "VALIDATION_ERROR", "검색어는 1–50자로 입력해 주세요.")
    return normalized


def _like_pattern(text: str, prefix_only: bool = False) -> str:
    escaped = text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"{escaped}%" if prefix_only else f"%{escaped}%"


def _keyword_id(db: Session, normalized: str) -> int:
    keyword = db.scalar(select(SearchKeyword).where(SearchKeyword.normalized == normalized))
    if keyword is not None:
        return keyword.id
    try:
        with db.begin_nested():
            keyword = SearchKeyword(normalized=normalized)
            db.add(keyword)
        return keyword.id
    except IntegrityError:
        return db.scalars(
            select(SearchKeyword.id).where(SearchKeyword.normalized == normalized)
        ).one()


# ---- 범위별 조회문 ----


def _posts_stmt(viewer: User | None, hidden: set[int], q: str):
    pattern = _like_pattern(q)
    return public_posts(viewer, hidden).where(
        or_(Post.title.ilike(pattern, escape="\\"), Post.content.ilike(pattern, escape="\\"))
    )


def _users_stmt(hidden: set[int], q: str):
    stmt = (
        select(User)
        .join(Profile, Profile.user_id == User.id)
        .where(
            User.status != "withdrawn",
            or_(
                User.handle.like(_like_pattern(q, prefix_only=True), escape="\\"),
                Profile.nickname.ilike(_like_pattern(q), escape="\\"),
            ),
        )
    )
    if hidden:
        stmt = stmt.where(User.id.notin_(hidden))
    return stmt


def _tags_stmt(q: str):
    """태그는 접두 일치. 반려된 태그는 검색에도 내보내지 않는다."""
    name = normalize_tag(q) or q
    return (
        select(Hashtag.name, func.count(Post.id).label("post_count"))
        .join(PostHashtag, PostHashtag.hashtag_id == Hashtag.id)
        .join(Post, (Post.id == PostHashtag.post_id) & (Post.status == "active"))
        .where(
            Hashtag.name.like(_like_pattern(name, prefix_only=True), escape="\\"),
            Hashtag.review_status != "rejected",
        )
        .group_by(Hashtag.id, Hashtag.name)
    )


def _count(db: Session, stmt) -> int:
    return db.scalar(select(func.count()).select_from(stmt.order_by(None).subquery())) or 0


def _user_page(db: Session, stmt, limit: int, cursor: str | None):
    condition = older_than(User.created_at, User.id, cursor)
    if condition is not None:
        stmt = stmt.where(condition)
    rows = list(
        db.scalars(stmt.order_by(User.created_at.desc(), User.id.desc()).limit(limit + 1)).unique()
    )
    page, next_cursor = split_page(rows, limit, key=lambda u: (u.created_at, u.id))
    return [summary(u) for u in page], next_cursor


def _tag_rows(db: Session, stmt, limit: int) -> list[TagResult]:
    rows = db.execute(stmt.order_by(func.count(Post.id).desc(), Hashtag.name).limit(limit))
    return [TagResult(name=name, post_count=count) for name, count in rows]


def approved_tag_names(db: Session, limit: int = SECTION_SIZE) -> list[str]:
    return list(
        db.scalars(
            select(Hashtag.name)
            .where(Hashtag.review_status == "approved")
            .order_by(Hashtag.created_at.desc())
            .limit(limit)
        )
    )


# ---- 통합 검색 (BE-SRCH-02·03) ----


def search(
    db: Session, raw_q: str, scope: str, viewer: User | None, limit: int, cursor: str | None
) -> SearchResponse:
    started = time.perf_counter()
    q = normalize_query(raw_q)
    hidden = blocked_user_ids(db, viewer.id if viewer else None)

    posts_stmt = _posts_stmt(viewer, hidden, q)
    users_stmt = _users_stmt(hidden, q)
    tags_stmt = _tags_stmt(q)
    counts = SearchCounts(
        posts=_count(db, posts_stmt), users=_count(db, users_stmt), tags=_count(db, tags_stmt)
    )
    response = SearchResponse(search_id=str(uuid.uuid4()), q=q, scope=scope, counts=counts)

    if scope == "all":
        posts = list(
            db.scalars(
                posts_stmt.order_by(Post.created_at.desc(), Post.id.desc()).limit(SECTION_SIZE)
            ).unique()
        )
        users, _ = _user_page(db, users_stmt, SECTION_SIZE, None)
        response.sections = SearchSections(
            posts=to_summaries(db, posts, viewer),
            users=users,
            tags=_tag_rows(db, tags_stmt, SECTION_SIZE),
        )
        result_count = counts.posts + counts.users + counts.tags
    elif scope == "posts":
        page = page_of(db, posts_stmt, viewer, limit, cursor)
        response.items, response.next_cursor = page.items, page.next_cursor
        result_count = counts.posts
    elif scope == "users":
        response.items, response.next_cursor = _user_page(db, users_stmt, limit, cursor)
        result_count = counts.users
    else:
        # 태그 결과는 글 수 순위라 커서 없이 상위 limit개만 준다.
        response.items = _tag_rows(db, tags_stmt, limit)
        result_count = counts.tags

    if result_count == 0:
        response.suggestions = Suggestions(tags=approved_tag_names(db))

    keyword_id = _keyword_id(db, q)
    write_event(
        db,
        "search.completed",
        "search_keyword",
        keyword_id,
        {
            "search_id": response.search_id,
            "keyword_id": keyword_id,
            "scope": scope,
            "result_count": result_count,
            "latency_ms": round((time.perf_counter() - started) * 1000),
        },
    )
    db.commit()
    return response


# ---- 공개 트렌드 (BE-SRCH-04·05) ----


def trend_tags(db: Session) -> TrendTagsResponse:
    """승인 태그의 최근 24시간 공개 글 수. 집계 테이블이 생기면 그쪽에서 읽도록 바꾼다."""
    now = utcnow()
    since = now - timedelta(hours=24)
    rows = db.execute(
        select(Hashtag.name, func.count(Post.id))
        .join(PostHashtag, PostHashtag.hashtag_id == Hashtag.id)
        .join(Post, Post.id == PostHashtag.post_id)
        .where(
            Hashtag.review_status == "approved",
            Post.status == "active",
            Post.created_at >= since,
        )
        .group_by(Hashtag.id, Hashtag.name)
        .order_by(func.count(Post.id).desc(), Hashtag.name)
        .limit(TREND_TAG_LIMIT)
    )
    return TrendTagsResponse(
        items=[TrendTag(name=name, post_count_24h=count) for name, count in rows],
        computed_at=now,
    )


def topic_not_found() -> AppError:
    return not_found("트렌드 토픽을 찾을 수 없습니다.")
