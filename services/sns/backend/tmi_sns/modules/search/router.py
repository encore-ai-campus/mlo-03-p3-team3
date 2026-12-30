from typing import Annotated, Literal
from urllib.parse import unquote
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Header, Query, Request, Response

import tmi_sns.modules.search.reformulations as reformulations
from tmi_sns.common.deps import Db, OptionalUser
from tmi_sns.common.ratelimit import limiter
from tmi_sns.core.config import settings
from tmi_sns.core.errors import AppError
from tmi_sns.core.pagination import DEFAULT_LIMIT, Limit
from tmi_sns.modules.ads.serving import search_ads
from tmi_sns.modules.posts.schemas import PostPage
from tmi_sns.modules.posts.service import posts_by_tag
from tmi_sns.modules.search import autocomplete, service
from tmi_sns.modules.search.corrections import Alternative, alternatives
from tmi_sns.modules.search.schemas import SearchResponse, TrendTagsResponse, TrendTopicsResponse
from tmi_sns.modules.search.topics import public_topics

router = APIRouter(prefix="/api", tags=["search"])

# 검색: 회원·IP별 1분에 60회 (API 공통 규칙 §1.6)
SEARCH_LIMIT = 60
SEARCH_WINDOW = 60


def _limit(request: Request, viewer: OptionalUser, bucket: str) -> None:
    who = f"user:{viewer.id}" if viewer else f"ip:{request.client.host if request.client else '-'}"
    limiter.consume(f"{bucket}:{who}", SEARCH_LIMIT, SEARCH_WINDOW)


@router.get("/search/corrections")
def search_corrections(
    request: Request,
    response: Response,
    viewer: OptionalUser,
    db: Db,
    x_search_prefix: Annotated[str, Header(min_length=1, max_length=600)],
) -> dict[str, list[Alternative]]:
    _limit(request, viewer, "corrections")
    response.headers["Cache-Control"] = "no-store"
    try:
        phrase = unquote(x_search_prefix, errors="strict")
    except UnicodeDecodeError:
        raise AppError(422, "VALIDATION_ERROR", "검색어 인코딩을 확인해 주세요.") from None
    return {"items": alternatives(db, phrase)}


@router.get("/search", response_model=SearchResponse)
def search(
    request: Request,
    background: BackgroundTasks,
    viewer: OptionalUser,
    db: Db,
    q: Annotated[str, Query(min_length=1, max_length=200)],
    scope: Literal["all", "posts", "users", "tags"] = "all",
    limit: Limit = DEFAULT_LIMIT,
    cursor: str | None = None,
    sort: Literal["latest", "popular"] = "latest",
    suggest: bool = False,
    ads: bool = False,
    x_search_visit: Annotated[str | None, Header()] = None,
    x_search_context: Annotated[str | None, Header()] = None,
) -> SearchResponse:
    """suggest는 멘션·채팅 상대 찾기에 쓴다. 검색 통계에 남기지 않고 횟수도 따로 센다(#196)."""
    suggest = suggest and scope == "users"
    _limit(request, viewer, "suggest" if suggest else "search")
    try:
        visit = UUID(x_search_visit) if x_search_visit and not suggest else None
    except ValueError:
        # 브라우저의 이용 단위가 손상되어도 검색 결과는 보여 준다.
        visit = None
    response, record, served = service.search(
        db,
        q,
        scope,
        viewer,
        limit,
        cursor,
        sort,
        es=getattr(request.state, "post_search", None),
        visit=visit,
        context=x_search_context,
    )
    if ads and not cursor and scope in ("all", "posts"):
        posts = response.sections.posts if response.sections else response.items
        if posts:
            response.ads = search_ads(db, viewer, response.q, posts[0].id)
    if not suggest:
        bind = db.get_bind()
        # 동기 기록이 새 연결을 얻기 전에 검색에 쓴 연결을 먼저 반환한다.
        db.close()
        if record is not None:
            if settings.activity_outbox_enabled:
                service.record_search(bind, record)
            else:
                background.add_task(service.record_search, bind, record)
        background.add_task(service.record_served, bind, served)
    return response


def _decode_keyword(value: str) -> str:
    # 입력은 접근 로그의 URL에 남지 않도록 헤더로 받는다.
    try:
        return unquote(value, errors="strict")
    except UnicodeDecodeError:
        raise AppError(422, "VALIDATION_ERROR", "검색어 인코딩을 확인해 주세요.") from None


@router.get("/search/reformulations")
def reformulation_keywords(
    request: Request,
    response: Response,
    viewer: OptionalUser,
    db: Db,
    x_search_prefix: Annotated[str, Header(min_length=1, max_length=600)],
) -> dict[str, list[str]]:
    _limit(request, viewer, "reformulations")
    response.headers["Cache-Control"] = "no-store"
    return {"items": reformulations.suggestions(db, _decode_keyword(x_search_prefix))}


@router.get("/search/autocomplete")
def autocomplete_keywords(
    request: Request,
    response: Response,
    viewer: OptionalUser,
    db: Db,
    x_search_prefix: Annotated[str, Header(min_length=1, max_length=600)],
) -> dict[str, list[str]]:
    _limit(request, viewer, "autocomplete")
    prefix = _decode_keyword(x_search_prefix)
    response.headers["Cache-Control"] = "no-store"
    return {"items": autocomplete.suggestions(db, prefix)}


@router.get("/trends/tags", response_model=TrendTagsResponse)
def trend_tags(db: Db, viewer: OptionalUser, response: Response) -> TrendTagsResponse:
    response.headers["Cache-Control"] = "private, no-store"
    return service.trend_tags(db, viewer)


@router.get("/trends/topics", response_model=TrendTopicsResponse)
def trend_topics(
    db: Db, response: Response, period: Literal["day", "week"] = "day"
) -> TrendTopicsResponse:
    response.headers["Cache-Control"] = "no-store"
    return public_topics(db, 1 if period == "day" else 7)


@router.get("/trends/topics/{topic_id}/posts", response_model=PostPage)
def trend_topic_posts(
    topic_id: int,
    db: Db,
    viewer: OptionalUser,
    response: Response,
    limit: Limit = DEFAULT_LIMIT,
    cursor: str | None = None,
) -> PostPage:
    response.headers["Cache-Control"] = "no-store"
    items = public_topics(db, 7, topic_id).items
    if not items:
        raise service.topic_not_found()
    return posts_by_tag(db, items[0].label, viewer, limit, cursor)
