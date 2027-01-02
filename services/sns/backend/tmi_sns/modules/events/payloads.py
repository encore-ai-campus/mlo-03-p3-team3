"""형식 파일을 만들 때 쓰는 나머지 이벤트의 내용 (docs/design/event-log.md §4).

값은 각 모듈이 이벤트를 남기는 곳에서 바로 만든다. 실제 이벤트가 여기와 다르면 테스트가 실패한다.
"""

from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field, PositiveInt

from tmi_sns.modules.posts.events import Payload


class LikePayload(Payload):
    user_id: int
    post_id: int


class LikeAddedPayload(LikePayload):
    impression_id: UUID | None = None


class FollowPayload(Payload):
    follower_id: int
    followee_id: int


class BlockPayload(Payload):
    blocker_id: int
    blocked_id: int


class AccountPayload(Payload):
    user_id: int


class ReportPayload(Payload):
    report_id: int
    reporter_id: int
    target_type: Literal["post", "comment", "user"]
    target_id: int
    reason_code: str


class ActionPayload(Payload):
    """target_id가 무엇의 번호인지는 type으로 알 수 없다. 필요하면 action_id로 찾는다."""

    action_id: int
    type: Literal["suspend", "unsuspend", "hide", "restore", "dismiss", "warn"]
    target_id: int


class AppealPayload(Payload):
    appeal_id: int
    action_id: int
    user_id: int


class SearchPayload(Payload):
    """검색어 원문은 넣지 않는다. 비회원이면 user_id는 null."""

    user_id: int | None
    search_id: UUID
    keyword_id: int
    scope: Literal["all", "posts", "users", "tags"]
    result_count: int
    latency_ms: int


class SearchRefinedPayload(SearchPayload):
    change: Literal["scope", "sort"]
    sort: Literal["latest", "popular"]


class SearchServedPayload(Payload):
    """검색 응답 한 쪽. 회원 번호 대신 검색 번호와 결과 안의 순위로 클릭을 연결한다."""

    user_id: None
    search_id: UUID
    scope: Literal["all", "posts", "users", "tags"]
    sort: Literal["latest", "popular"]
    rank_basis: Literal["search", "page"]
    first_position: PositiveInt
    post_ids: list[Annotated[int, Field(gt=0, lt=2**63)]] = Field(max_length=50)


class AdServedPayload(Payload):
    user_id: int | None
    impression_id: UUID
    creative_id: int
    campaign_id: int
    placement: Literal["feed", "search"]
    # 2026-12-29에 더했다. 그 전의 이벤트에는 없다.
    slot_index: int | None = None  # 그 쪽에서 몇 번째 글 뒤인지
    match_reason: Literal["interest", "general", "context"] | None = None
    is_personalized: bool | None = None  # 내보낼 때 맞춤형 광고를 켜 두었는지


class FeedServedPayload(Payload):
    """추천 피드 한 쪽. 두 목록은 길이와 순서가 같다."""

    user_id: int | None
    feed_request_id: UUID
    ranker_version: str
    first_position: int
    post_ids: list[int]
    candidate_sources: list[Literal["popular", "following", "discovery", "repost"]]


class AdHiddenPayload(Payload):
    user_id: int
    creative_id: int


class InterestRestoredPayload(Payload):
    user_id: int
    post_id: int


class NotInterestedPayload(InterestRestoredPayload):
    """impression_id는 누를 때 보이던 노출. 화면이 보낸 값이라 확인하고 쓴다."""

    impression_id: UUID | None = None
