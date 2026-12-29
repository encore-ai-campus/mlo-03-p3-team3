"""형식 파일을 만들 때 쓰는 나머지 이벤트의 내용 (docs/design/event-log.md §4).

값은 각 모듈이 이벤트를 남기는 곳에서 바로 만든다. 실제 이벤트가 여기와 다르면 테스트가 실패한다.
"""

from typing import Literal
from uuid import UUID

from tmi_sns.modules.posts.events import Payload


class LikePayload(Payload):
    user_id: int
    post_id: int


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


class AdServedPayload(Payload):
    user_id: int | None
    impression_id: UUID
    creative_id: int
    campaign_id: int
    placement: Literal["feed"]


class AdHiddenPayload(Payload):
    user_id: int
    creative_id: int
