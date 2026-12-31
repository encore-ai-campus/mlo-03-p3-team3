"""통합 검색·공개 트렌드 조회 (BE-SRCH-01–05).

ES를 켜면 두 글자 이상 게시물 검색에 사용한다. 원문 검색어는 저장·로그·이벤트에 남기지 않고,
정규화한 검색어 사전(search_keywords)의 ID만 이벤트에 넣는다.
"""

import logging
import math
import re
import time
import unicodedata
import uuid
from datetime import timedelta
from typing import NamedTuple
from uuid import UUID

import httpx2
from sqlalchemy import case, func, or_, select, union
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from tmi_sns.common.event_log import log_event
from tmi_sns.core.config import settings
from tmi_sns.core.errors import AppError, not_found, service_unavailable
from tmi_sns.core.pagination import MAX_CURSOR_IDS, decode_ids, encode_cursor, older_than
from tmi_sns.db.base import utcnow
from tmi_sns.modules.accounts.models import Profile, User
from tmi_sns.modules.events.payloads import SearchServedPayload
from tmi_sns.modules.posts.models import Hashtag, Post, PostHashtag
from tmi_sns.modules.posts.service import posts_in_order, public_posts, ranked_page, to_summaries
from tmi_sns.modules.posts.tags import normalize_tag
from tmi_sns.modules.search import directory, es_repository, tracking
from tmi_sns.modules.search.models import SearchKeyword
from tmi_sns.modules.search.schemas import (
    SearchCounts,
    SearchResponse,
    SearchSections,
    Suggestions,
    TagResult,
    TrendTag,
    TrendTagsResponse,
)
from tmi_sns.modules.social.models import Follow
from tmi_sns.modules.social.service import blocked_user_ids, summary

logger = logging.getLogger("app.search")

MAX_QUERY_LENGTH = 50
SECTION_SIZE = 5
TREND_TAG_LIMIT = 10
TREND_TAG_AUTHORS = 5  # 서로 다른 작성자가 이만큼 쓴 태그만 인기 태그에 올린다(TR06)
# 연락처나 주소로 보이는 태그. 관리자 API의 PRIVATE과 같은 규칙이다.
PRIVATE_TAG = re.compile(r"(?i)\d(?:[\s()._/‐‑‒–—―−-]*\d){6}|@|https?:|www\.")
# 개수는 여기까지만 센다. 넘으면 counts_capped에 범위 이름을 넣고 화면은 "100+"로 보여 준다.
COUNT_CAP = 100
# 인기순은 최신 일치 글 이만큼만 다시 정렬한다. 전체를 정렬하면 DB CPU가 결과 수에 비례해 늘어난다.
POPULAR_WINDOW = MAX_CURSOR_IDS
POPULAR_HALF_LIFE_HOURS = 72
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
        # 같은 새 검색어를 다른 요청이 먼저 저장했다. MariaDB 기본 격리 수준에서는 이 트랜잭션의
        # 일반 조회에 그 행이 보이지 않으므로, 최신 행을 읽는 잠금 조회를 쓴다.
        return db.scalars(
            select(SearchKeyword.id)
            .where(SearchKeyword.normalized == normalized)
            .with_for_update(read=True)
        ).one()


# ---- 범위별 조회문 ----


def _posts_stmt(viewer: User | None, hidden: set[int], q: str):
    pattern = _like_pattern(q)
    # 컬럼 정렬 규칙(utf8mb4_unicode_ci)이 대소문자를 구분하지 않는다.
    # ilike는 행마다 lower()를 붙여 스캔만 느려진다(#156).
    return public_posts(viewer, hidden).where(
        or_(Post.title.like(pattern, escape="\\"), Post.content.like(pattern, escape="\\"))
    )


def _users_stmt(hidden: set[int], q: str, es=None):
    # 두 조건을 OR로 묶으면 회원 전체를 profiles와 한 명씩 연결한다(#179).
    # 닉네임은 profiles만 훑고 핸들은 인덱스로 찾은 뒤 합쳐서, 일치한 회원만 읽는다.
    nicknames = select(Profile.user_id.label("id")).where(
        Profile.nickname.like(_like_pattern(q), escape="\\")
    )
    handles = select(User.id).where(
        User.handle.like(_like_pattern(q, prefix_only=True), escape="\\")
    )
    ids = directory.candidates(es, "user", q)
    if ids is not None:
        nicknames = nicknames.where(Profile.user_id.in_(ids))
        handles = handles.where(User.id.in_(ids))
    matched = union(nicknames, handles).subquery()
    stmt = select(User).join(matched, matched.c.id == User.id).where(User.status != "withdrawn")
    if hidden:
        stmt = stmt.where(User.id.notin_(hidden))
    return stmt


def _tag_posts(viewer: User | None, hidden: set[int]):
    """태그별 글 목록과 같은 공개 조건을 건수·순위·추천에 적용한다."""
    return public_posts(viewer, hidden).join_from(Post, PostHashtag, PostHashtag.post_id == Post.id)


def _tags_stmt(viewer: User | None, hidden: set[int], q: str, es=None):
    name = normalize_tag(q) or q
    stmt = (
        _tag_posts(viewer, hidden)
        .join(Hashtag, Hashtag.id == PostHashtag.hashtag_id)
        .with_only_columns(Hashtag.id, Hashtag.name, func.count(Post.id).label("post_count"))
        .where(
            Hashtag.name.like(_like_pattern(name, prefix_only=True), escape="\\"),
            Hashtag.review_status != "rejected",
        )
        .group_by(Hashtag.id, Hashtag.name)
    )
    ids = directory.candidates(es, "tag", name)
    return stmt.where(Hashtag.id.in_(ids)) if ids is not None else stmt


def _page_ids(
    db: Session, stmt, model, limit: int, cursor: str | None, *, es=None, q="", hidden=None
):
    """최신순 한 쪽의 id와 다음 커서, 첫 쪽이면 전체 개수(COUNT_CAP까지)를 조회 한 번으로 구한다.

    COUNT를 따로 실행하면 같은 스캔을 두 번 한다(#142). 이어지는 쪽에서는 개수를 세지 않는다.
    """
    fetch = limit + 1 if cursor else max(limit, COUNT_CAP) + 1
    stmt = stmt.with_only_columns(model.id, model.created_at)
    if es is not None:
        rows = es_repository.verified_rows(es, db, stmt, q, hidden, fetch, cursor)
    else:
        condition = older_than(model.created_at, model.id, cursor)
        if condition is not None:
            stmt = stmt.where(condition)
        rows = db.execute(
            stmt.order_by(model.created_at.desc(), model.id.desc()).limit(fetch)
        ).all()
    page = rows[:limit]
    next_cursor = encode_cursor(page[-1].created_at, page[-1].id) if len(rows) > limit else None
    return [row.id for row in page], next_cursor, None if cursor else len(rows)


def _users(db: Session, ids: list[int]):
    if not ids:
        return [], []
    found = {u.id: u for u in db.scalars(select(User).where(User.id.in_(ids))).unique()}
    returned = [i for i in ids if i in found]
    return [summary(found[i]) for i in returned], returned


def _tag_rows(db: Session, stmt, limit: int) -> tuple[list[TagResult], int, list[int]]:
    rows = db.execute(
        stmt.order_by(func.count(Post.id).desc(), Hashtag.name).limit(max(limit, COUNT_CAP) + 1)
    ).all()
    page = rows[:limit]
    return (
        [TagResult(name=name, post_count=count) for _, name, count in page],
        len(rows),
        [number for number, _, _ in page],
    )


def _popular_ids(db: Session, stmt, viewer: User | None, q: str, hidden: set[int], es) -> list[int]:
    """최신 일치 글 POPULAR_WINDOW개를 글자 일치·반응·팔로우·시간으로 다시 정렬한다.

    참고한 원본과 바꾼 이유는 docs/design/recommendation-reference.md B1에 있다.
    """
    pattern = _like_pattern(q)
    # 바깥 %만 제거해, 입력의 %, _, 역슬래시는 정확 일치에서도 글자로 처리한다.
    in_title = case(
        (Post.title.like(pattern[1:-1], escape="\\"), 6),
        (Post.title.like(pattern, escape="\\"), 3),
        else_=1,
    )
    stmt = stmt.with_only_columns(
        Post.id,
        Post.author_id,
        Post.like_count,
        Post.comment_count,
        Post.created_at,
        in_title.label("in_title"),
    )
    if es is not None:
        rows = es_repository.verified_rows(es, db, stmt, q, hidden, POPULAR_WINDOW)
    else:
        rows = db.execute(
            stmt.order_by(Post.created_at.desc(), Post.id.desc()).limit(POPULAR_WINDOW)
        ).all()
    if not rows:
        return []
    ids = [row.id for row in rows]
    tagged = set(
        db.scalars(
            select(PostHashtag.post_id)
            .join(Hashtag, Hashtag.id == PostHashtag.hashtag_id)
            .where(
                PostHashtag.post_id.in_(ids),
                Hashtag.name == (normalize_tag(q) or q),
                Hashtag.review_status == "approved",
            )
        )
    )
    followed: set[int] = set()
    if viewer is not None:
        followed = set(
            db.scalars(select(Follow.followee_id).where(Follow.follower_id == viewer.id))
        )
    now = utcnow()

    def score(row) -> float:
        # 인기도는 최대 1.3점이다. 오래된 제목 정확 일치도 부분 일치+태그(4.5)를 앞선다.
        relevance = row.in_title + 1.5 * (row.id in tagged)
        reaction = math.log1p(row.like_count + 3 * row.comment_count)
        popularity = 0.2 + 0.95 * reaction / (reaction + 4) + 0.15 * (row.author_id in followed)
        hours = max(0.0, (now - row.created_at).total_seconds() / 3600)
        return relevance + popularity * 0.5 ** (hours / POPULAR_HALF_LIFE_HOURS)

    return [row.id for row in sorted(rows, key=lambda row: (-score(row), -row.id))]


def approved_tag_names(db: Session, viewer: User | None, hidden: set[int]) -> list[str]:
    visible = _tag_posts(viewer, hidden).where(PostHashtag.hashtag_id == Hashtag.id)
    return list(
        db.scalars(
            select(Hashtag.name)
            .where(Hashtag.review_status == "approved", visible.exists())
            .order_by(Hashtag.created_at.desc())
            .limit(SECTION_SIZE)
        )
    )


# ---- 통합 검색 (BE-SRCH-02·03) ----


class SearchRecord(NamedTuple):
    search_id: str
    normalized: str
    scope: str
    result_count: int
    latency_ms: int
    user_id: int | None
    action: str
    sort: str


def search(
    db: Session,
    raw_q: str,
    scope: str,
    viewer: User | None,
    limit: int,
    cursor: str | None,
    sort: str = "latest",
    *,
    es: httpx2.Client | None = None,
    visit: UUID | None = None,
    context: str | None = None,
) -> tuple[SearchResponse, SearchRecord | None, dict]:
    """검색 응답, 첫 조회·조건 변경 기록, 검색어와 회원 정보가 없는 페이지 기록을 준다."""
    started = time.perf_counter()
    q = normalize_query(raw_q)
    if len(q) == 1:
        es = None  # 2-gram으로 한 글자는 검색할 수 없다.
    hidden = blocked_user_ids(db, viewer.id if viewer else None)
    response = SearchResponse(search_id=str(uuid.uuid4()), q=q, scope=scope, counts=SearchCounts())
    counts: dict[str, int | None] = {}
    user_id = viewer.id if viewer else None
    user_ids: list[int] = []
    tag_ids: list[int] = []

    if scope == "all":
        post_ids, _, counts["posts"] = _page_ids(
            db, _posts_stmt(viewer, hidden, q), Post, SECTION_SIZE, None, es=es, q=q, hidden=hidden
        )
        user_ids, _, counts["users"] = _page_ids(
            db, _users_stmt(hidden, q, es), User, SECTION_SIZE, None
        )
        users, user_ids = _users(db, user_ids)
        tags, counts["tags"], tag_ids = _tag_rows(
            db, _tags_stmt(viewer, hidden, q, es), SECTION_SIZE
        )
        response.sections = SearchSections(
            posts=to_summaries(db, posts_in_order(db, post_ids, viewer, hidden), viewer),
            users=users,
            tags=tags,
        )
        cursor = None
    elif scope == "posts" and sort == "popular":
        stmt = _posts_stmt(viewer, hidden, q)
        if cursor:
            # 고정한 순서는 유지하되 글 수정·삭제와 새 차단을 반영한 뒤 한 쪽을 채운다.
            ids = list(dict.fromkeys(decode_ids(cursor)))
            visible = set(db.scalars(stmt.with_only_columns(Post.id).where(Post.id.in_(ids))))
            ids = [i for i in ids if i in visible]
        else:
            ids = _popular_ids(db, stmt, viewer, q, hidden, es)
        page = ranked_page(db, ids, viewer, hidden, limit)
        response.items, response.next_cursor = page.items, page.next_cursor
        counts["posts"] = None if cursor else len(ids)
    elif scope == "posts":
        ids, response.next_cursor, counts["posts"] = _page_ids(
            db, _posts_stmt(viewer, hidden, q), Post, limit, cursor, es=es, q=q, hidden=hidden
        )
        response.items = to_summaries(db, posts_in_order(db, ids, viewer, hidden), viewer)
    elif scope == "users":
        ids, response.next_cursor, counts["users"] = _page_ids(
            db, _users_stmt(hidden, q, es), User, limit, cursor
        )
        response.items, user_ids = _users(db, ids)
    else:
        # 태그 결과는 글 수 순위라 커서 없이 상위 limit개만 준다.
        response.items, counts["tags"], tag_ids = _tag_rows(
            db, _tags_stmt(viewer, hidden, q, es), limit
        )
        cursor = None

    sort = sort if scope == "posts" else "latest"
    # 최종 응답의 글 순서대로 클릭 증명과 페이지 기록을 만든다.
    posts = (
        response.sections.posts if response.sections else response.items if scope == "posts" else []
    )
    served_ids = [post.id for post in posts]
    action, first_position = tracking.track(
        response, user_id, visit, context, sort, cursor, served_ids, user_ids, tag_ids
    )
    served = {
        "user_id": None,
        "search_id": response.search_id,
        "scope": scope,
        "sort": sort,
        "rank_basis": "search" if first_position is not None else "page",
        "first_position": first_position or 1,
        "post_ids": served_ids,
    }
    if cursor:
        # 이어 받기는 새 검색이 아니므로 반환한 쪽만 남긴다.
        return response, None, served

    response.counts_capped = [name for name, n in counts.items() if n and n > COUNT_CAP]
    response.counts = SearchCounts(
        **{name: None if n is None else min(n, COUNT_CAP) for name, n in counts.items()}
    )
    result_count = sum(min(n or 0, COUNT_CAP) for n in counts.values())
    if result_count == 0:
        response.suggestions = Suggestions(tags=approved_tag_names(db, viewer, hidden))

    latency_ms = round((time.perf_counter() - started) * 1000)
    if action is None:
        return response, None, served
    record = SearchRecord(
        response.search_id, q, scope, result_count, latency_ms, user_id, action, sort
    )
    return response, record, served


def record_served(bind, served: dict) -> None:
    """페이지 기록은 응답 뒤 별도 트랜잭션으로 남긴다. 실패해도 검색을 다시 시키지 않는다."""
    try:
        SearchServedPayload.model_validate(served)
        with Session(bind) as db:
            log_event("search.served", "search", 0, served, db=db)
    except Exception as error:
        logger.error("search served failed: %s", type(error).__name__)


def record_search(bind, record: SearchRecord) -> None:
    """첫 검색과 같은 검색에서 범위·정렬을 바꾼 요청을 구분한다."""
    try:
        with Session(bind) as db:
            keyword_id = _keyword_id(db, record.normalized)
            payload = {
                "user_id": record.user_id,
                "search_id": record.search_id,
                "keyword_id": keyword_id,
                "scope": record.scope,
                "result_count": record.result_count,
                "latency_ms": record.latency_ms,
            }
            kind = "search.completed"
            if record.action != "start":
                kind = "search.refined"
                payload.update(change=record.action, sort=record.sort)
            log_event(kind, "search_keyword", keyword_id, payload, db=db)
    except Exception as error:
        # 예외 메시지에 검색어가 들어갈 수 있어 종류만 남긴다.
        logger.error("search record failed: %s", type(error).__name__)
        if settings.activity_outbox_enabled:
            raise service_unavailable() from None


# ---- 공개 트렌드 (BE-SRCH-04·05) ----


def trend_tags(db: Session, viewer: User | None) -> TrendTagsResponse:
    """반려하지 않은 태그의 최근 24시간 공개 글 수(#692). 집계 테이블이 생기면 거기서 읽는다."""
    now = utcnow()
    since = now - timedelta(hours=24)
    hidden = blocked_user_ids(db, viewer.id if viewer else None)
    rows = db.execute(
        _tag_posts(viewer, hidden)
        .join(Hashtag, Hashtag.id == PostHashtag.hashtag_id)
        .with_only_columns(Hashtag.name, func.count(Post.id))
        .where(
            Hashtag.review_status != "rejected",
            Post.created_at >= since,
            Post.created_at <= now,
        )
        .group_by(Hashtag.id, Hashtag.name)
        .having(func.count(Post.author_id.distinct()) >= TREND_TAG_AUTHORS)
        .order_by(func.count(Post.id).desc(), Hashtag.name)
    )
    shown = [(name, count) for name, count in rows if not PRIVATE_TAG.search(name)]
    return TrendTagsResponse(
        items=[
            TrendTag(name=name, post_count_24h=count) for name, count in shown[:TREND_TAG_LIMIT]
        ],
        computed_at=now,
    )


def topic_not_found() -> AppError:
    return not_found("트렌드 토픽을 찾을 수 없습니다.")
