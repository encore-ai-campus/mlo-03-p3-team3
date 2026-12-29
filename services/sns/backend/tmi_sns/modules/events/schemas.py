"""화면이 보내는 행동 이벤트 (docs/design/behavior-events.md §3·§5)."""

from datetime import datetime
from typing import Annotated, Any, Literal, Self
from uuid import UUID

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    TypeAdapter,
    create_model,
    model_validator,
)

MAX_EVENTS = 20
HOUR_MS = 3_600_000

Millis = Annotated[int, Field(ge=0, le=HOUR_MS, strict=True)]
Count = Annotated[int, Field(ge=0, le=1000, strict=True)]
PostId = Annotated[int, Field(gt=0, lt=2**63, strict=True)]
Surface = Literal["home_recommended", "home_latest", "home_following", "post_detail"]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Exposure(Strict):
    """게시물과 광고가 함께 쓰는, 한 번 보인 기록."""

    surface: Surface
    position: Annotated[int, Field(ge=1, le=100_000, strict=True)] | None
    nth: Annotated[int, Field(ge=1, le=1000, strict=True)]
    visible_ms: Millis
    max_continuous_ms: Millis
    primary_ms: Millis
    max_ratio: Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)]
    exit_reason: Literal["scroll", "navigate", "hidden", "removed"]

    @model_validator(mode="after")
    def parts_fit_total(self) -> Self:
        if max(self.max_continuous_ms, self.primary_ms) > self.visible_ms:
            raise ValueError("연속 시간과 가장 크게 보인 시간은 전체 시간을 넘을 수 없다")
        return self


class ExposedPayload(Exposure):
    """게시물이 화면에 보였다가 사라질 때 한 번."""

    impression_id: UUID
    post_id: PostId
    content_type: Literal["text", "image", "video"]
    # 추천 탭에서만 있다. 2026-12-29에 더했다.
    feed_request_id: UUID | None = None
    # 보이기 시작한 시각. occurred_at은 사라진 시각이고 그 사이 멈춘 시간은 알 수 없다.
    started_at: AwareDatetime | None = None


class ViewedPayload(Strict):
    """상세를 열었을 때 바로 한 번."""

    impression_id: UUID
    post_id: PostId
    # 목록에서 눌러 왔으면 그 목록의 노출 번호. 2026-12-29에 더했다.
    from_impression_id: UUID | None = None


class WatchedPayload(Strict):
    """동영상을 한 번이라도 재생한 게시물이 사라질 때 한 번."""

    impression_id: UUID
    post_id: PostId
    surface: Surface
    duration_ms: Annotated[int, Field(ge=1, le=6 * HOUR_MS, strict=True)]
    watched_ms: Millis
    covered_ms: Annotated[int, Field(ge=0, le=6 * HOUR_MS, strict=True)]
    max_progress_pct: Annotated[int, Field(ge=0, le=100, strict=True)]
    play_count: Annotated[int, Field(ge=1, le=1000, strict=True)]
    pause_count: Count
    seek_count: Count
    replay_count: Count
    autoplay: bool
    completed: bool

    @model_validator(mode="after")
    def covered_fits_duration(self) -> Self:
        # 브라우저가 알려 주는 길이와 재생 구간은 조금 어긋날 수 있다.
        if self.covered_ms > self.duration_ms + 1000:
            raise ValueError("본 구간은 동영상 길이를 넘을 수 없다")
        return self


# 광고를 내보낼 때 서버가 서명한 값. 노출·광고·캠페인 번호는 화면이 보내지 않고 여기서 읽는다.
Token = Annotated[str, Field(min_length=1, max_length=600)]


class AdViewedPayload(Strict):
    """유효 노출 조건을 채운 순간 한 번."""

    impression_token: Token
    visible_ms: Annotated[int, Field(ge=1000, le=HOUR_MS, strict=True)]


class AdExposedPayload(Exposure):
    """광고가 화면에 보였다가 사라질 때 한 번."""

    impression_token: Token


class AdClickedPayload(Strict):
    impression_token: Token


class ResultClickPayload(Strict):
    result_token: Token


class SearchResult(Strict):
    """검색 결과에 딸린 서명을 확인한 뒤 채우는 값."""

    search_id: UUID
    scope: Literal["all", "posts", "users", "tags"]
    sort: Literal["latest", "popular"]
    object_type: Literal["post", "user", "tag"]
    object_id: PostId
    rank: Annotated[int, Field(ge=1, strict=True)]


class ClientEvent(Strict):
    # 화면이 만든다. 다시 보내도 같은 값이라 받는 쪽이 중복을 거를 수 있다.
    event_id: UUID
    occurred_at: AwareDatetime


class PostExposed(ClientEvent):
    event_type: Literal["post.exposed"]
    payload: ExposedPayload


class PostViewed(ClientEvent):
    event_type: Literal["post.viewed"]
    payload: ViewedPayload


class VideoWatched(ClientEvent):
    event_type: Literal["video.watched"]
    payload: WatchedPayload


class AdViewed(ClientEvent):
    event_type: Literal["ad.viewed"]
    payload: AdViewedPayload


class AdExposed(ClientEvent):
    event_type: Literal["ad.exposed"]
    payload: AdExposedPayload


class AdClicked(ClientEvent):
    event_type: Literal["ad.clicked"]
    payload: AdClickedPayload


class SearchResultClicked(ClientEvent):
    event_type: Literal["search.result_clicked"]
    payload: ResultClickPayload


EVENT_TYPES = (
    PostExposed,
    PostViewed,
    VideoWatched,
    AdViewed,
    AdExposed,
    AdClicked,
    SearchResultClicked,
)
Event = TypeAdapter(
    Annotated[
        PostExposed
        | PostViewed
        | VideoWatched
        | AdViewed
        | AdExposed
        | AdClicked
        | SearchResultClicked,
        Field(discriminator="event_type"),
    ]
)


class EventBatch(Strict):
    session_id: UUID
    sent_at: AwareDatetime
    device: Literal["mobile", "desktop"]
    # 하나가 잘못돼도 나머지는 받으려고 한 건씩 따로 검사한다.
    events: Annotated[list[dict[str, Any]], Field(min_length=1, max_length=MAX_EVENTS)]


class BatchResult(BaseModel):
    accepted: int
    rejected: int


class AdIds(BaseModel):
    """토큰을 확인한 뒤 서버가 채우는 값."""

    impression_id: UUID
    creative_id: int
    campaign_id: int


def contract(model: type[ClientEvent]) -> dict[str, Any]:
    """Kafka로 나가는 메시지의 형식. contracts/events/에 저장한 파일과 같아야 한다."""
    name = model.model_fields["event_type"].annotation.__args__[0]
    fields = dict(model.model_fields["payload"].annotation.model_fields)
    target = "post"
    if fields.pop("impression_token", None):
        target = "ad_creative"
        fields |= AdIds.model_fields
    elif fields.pop("result_token", None):
        target = "search_result"
        fields |= SearchResult.model_fields
    SentPayload = create_model(
        "SentPayload",
        __base__=Strict,
        **{key: (field.annotation, field) for key, field in fields.items()},
        user_id=(int | None, ...),
    )

    class Message(Strict):
        event_id: UUID
        event_type: Literal[name]
        schema_version: Literal[1]
        occurred_at: datetime
        received_at: datetime
        session_id: UUID
        device: Literal["mobile", "desktop"]
        aggregate_type: Literal[target]
        aggregate_id: int
        payload: SentPayload

    return (
        {"$schema": "https://json-schema.org/draft/2020-12/schema"}
        | Message.model_json_schema(mode="serialization")
        | {"title": f"{name} v1"}
    )
