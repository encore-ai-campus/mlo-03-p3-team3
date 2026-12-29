from typing import Annotated, Literal

from fastapi import APIRouter, BackgroundTasks, Query, Request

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
) -> SearchResponse:
    """suggest는 @ 자동 완성용 회원 찾기다. 검색 통계에 남기지 않고 횟수도 따로 센다(#196)."""
    suggest = suggest and scope == "users"
    who = f"user:{viewer.id}" if viewer else f"ip:{request.client.host if request.client else '-'}"
    bucket = "suggest" if suggest else "search"
    limiter.consume(f"{bucket}:{who}", SEARCH_LIMIT, SEARCH_WINDOW)
    response, record = service.search(
        db, q, scope, viewer, limit, cursor, sort, es=getattr(request.state, "post_search", None)
    )
    if record is not None and not suggest:
        bind = db.get_bind()
        # 요청의 세션은 응답 뒤 작업까지 끝나야 닫힌다. 여기서 연결을 돌려주지 않으면 기록용 연결을
        # 기다리는 검색끼리 연결 풀을 다 채우고 서로 멈춘다.
        db.close()
        if settings.activity_outbox_enabled:
            service.record_search(bind, record)
        else:
            background.add_task(service.record_search, bind, record)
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
