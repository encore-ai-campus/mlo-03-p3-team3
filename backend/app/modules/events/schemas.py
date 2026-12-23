"""화면이 보내는 행동 이벤트 (docs/design/behavior-events.md §3·§5)."""

from datetime import datetime
from typing import Annotated, Any, Literal, Self
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, TypeAdapter, model_validator

MAX_EVENTS = 20
HOUR_MS = 3_600_000

Millis = Annotated[int, Field(ge=0, le=HOUR_MS, strict=True)]
Count = Annotated[int, Field(ge=0, le=1000, strict=True)]
PostId = Annotated[int, Field(gt=0, lt=2**63, strict=True)]
Surface = Literal["home_recommended", "home_latest", "home_following", "post_detail"]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ExposedPayload(Strict):
    """게시물이 화면에 보였다가 사라질 때 한 번."""

    impression_id: UUID
    post_id: PostId
    content_type: Literal["text", "image", "video"]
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


class ViewedPayload(Strict):
    """상세를 열었을 때 바로 한 번."""

    impression_id: UUID
    post_id: PostId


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


EVENT_TYPES = (PostExposed, PostViewed, VideoWatched)
Event = TypeAdapter(
    Annotated[PostExposed | PostViewed | VideoWatched, Field(discriminator="event_type")]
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


def contract(model: type[ClientEvent]) -> dict[str, Any]:
    """Kafka로 나가는 메시지의 형식. contracts/events/에 저장한 파일과 같아야 한다."""
    name = model.model_fields["event_type"].annotation.__args__[0]
    payload = model.model_fields["payload"].annotation

    class SentPayload(payload):
        user_id: int | None

    class Message(Strict):
        event_id: UUID
        event_type: Literal[name]
        schema_version: Literal[1]
        occurred_at: datetime
        received_at: datetime
        session_id: UUID
        device: Literal["mobile", "desktop"]
        aggregate_type: Literal["post"]
        aggregate_id: int
        payload: SentPayload

    return (
        {"$schema": "https://json-schema.org/draft/2020-12/schema"}
        | Message.model_json_schema(mode="serialization")
        | {"title": f"{name} v1"}
    )
