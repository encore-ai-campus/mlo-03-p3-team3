from pydantic import BaseModel

from app.common.schemas import UserSummary, UtcTimestamp
from app.modules.posts.schemas import PostSummary


class TagResult(BaseModel):
    name: str
    post_count: int


class SearchCounts(BaseModel):
    posts: int
    users: int
    tags: int


class SearchSections(BaseModel):
    """scope=all일 때 범위별 상위 5개."""

    posts: list[PostSummary]
    users: list[UserSummary]
    tags: list[TagResult]


class Suggestions(BaseModel):
    tags: list[str]


class SearchResponse(BaseModel):
    """scope가 posts·users·tags이면 items(커서 목록), all이면 sections를 준다.

    결과가 0건이면 suggestions에 승인된 태그를 준다.
    오류는 HTTP 오류로 보내서 화면이 0건과 실패를 구분한다.
    """

    search_id: str
    q: str
    scope: str
    counts: SearchCounts
    items: list[PostSummary] | list[UserSummary] | list[TagResult] = []
    next_cursor: str | None = None
    sections: SearchSections | None = None
    suggestions: Suggestions | None = None


class TrendTag(BaseModel):
    name: str
    post_count_24h: int


class TrendTagsResponse(BaseModel):
    items: list[TrendTag]
    computed_at: UtcTimestamp
    # 집계 테이블(tmi_analytics) 준비 전에는 업무 DB에서 바로 계산한 잠정값이다.
    is_provisional: bool = True


class TrendTopicsResponse(BaseModel):
    items: list[dict]
    computed_at: UtcTimestamp | None = None
