from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Header, Query, Request

from tmi_sns.common.deps import Db, OptionalUser
from tmi_sns.common.ratelimit import limiter
from tmi_sns.core.config import settings
from tmi_sns.core.pagination import DEFAULT_LIMIT, Limit
from tmi_sns.modules.posts.schemas import PostPage
from tmi_sns.modules.search import service
from tmi_sns.modules.search.schemas import SearchResponse, TrendTagsResponse, TrendTopicsResponse

router = APIRouter(prefix="/api", tags=["search"])

# 검색: 회원·IP별 1분에 60회 (API 공통 규칙 §1.6)
SEARCH_LIMIT = 60
SEARCH_WINDOW = 60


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
    x_search_visit: Annotated[str | None, Header()] = None,
    x_search_context: Annotated[str | None, Header()] = None,
) -> SearchResponse:
    """suggest는 멘션·채팅 상대 찾기에 쓴다. 검색 통계에 남기지 않고 횟수도 따로 센다(#196)."""
    suggest = suggest and scope == "users"
    who = f"user:{viewer.id}" if viewer else f"ip:{request.client.host if request.client else '-'}"
    bucket = "suggest" if suggest else "search"
    limiter.consume(f"{bucket}:{who}", SEARCH_LIMIT, SEARCH_WINDOW)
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


@router.get("/trends/tags", response_model=TrendTagsResponse)
def trend_tags(db: Db) -> TrendTagsResponse:
    return service.trend_tags(db)


@router.get("/trends/topics", response_model=TrendTopicsResponse)
def trend_topics(period: Literal["day", "week"] = "day") -> TrendTopicsResponse:
    """트렌드 파이프라인(데이터·통계)이 준비될 때까지 빈 목록을 준다."""
    return TrendTopicsResponse(items=[])


@router.get("/trends/topics/{topic_id}/posts", response_model=PostPage)
def trend_topic_posts(
    topic_id: int, limit: Limit = DEFAULT_LIMIT, cursor: str | None = None
) -> PostPage:
    # 승인된 토픽이 아직 없으므로 모든 ID가 404다.
    raise service.topic_not_found()
