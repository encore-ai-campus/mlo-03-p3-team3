from pydantic import BaseModel

from tmi_sns.common.schemas import UserSummary, UtcTimestamp
from tmi_sns.modules.ads.schemas import AdSlot
from tmi_sns.modules.posts.schemas import PostSummary


class TagResult(BaseModel):
    name: str
    post_count: int


class SearchCounts(BaseModel):
    """요청한 scope의 개수(최대 100). 세지 않은 범위와 이어지는 쪽은 null이다."""

    posts: int | None = None
    users: int | None = None
    tags: int | None = None


class SearchSections(BaseModel):
    """scope=all일 때 범위별 상위 5개."""

    posts: list[PostSummary]
    users: list[UserSummary]
    tags: list[TagResult]


class Suggestions(BaseModel):
    tags: list[str]


class SearchTracking(BaseModel):
    """각 배열은 응답의 해당 유형과 같은 순서다. 화면은 토큰만 돌려준다."""

    context: str
    posts: list[str]
    users: list[str]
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
    tracking: SearchTracking | None = None
    # 100건을 넘어 다 세지 않은 범위. 화면은 "100+"로 보여 준다.
    counts_capped: list[str] = []
    items: list[PostSummary] | list[UserSummary] | list[TagResult] = []
    next_cursor: str | None = None
    sections: SearchSections | None = None
    suggestions: Suggestions | None = None
    ads: list[AdSlot] = []


class TrendTag(BaseModel):
    name: str
    post_count_24h: int


class TrendTagsResponse(BaseModel):
    items: list[TrendTag]
    computed_at: UtcTimestamp
    # 집계 테이블(tmi_admin) 준비 전에는 업무 DB에서 바로 계산한 잠정값이다.
    is_provisional: bool = True


class TrendTopic(BaseModel):
    id: int
    label: str
    keywords: list[str]
    post_count: int


class TrendTopicsResponse(BaseModel):
    items: list[TrendTopic]
    computed_at: UtcTimestamp | None = None
