from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from pydantic import ValidationError
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from tmi_sns.common.event_log import publish
from tmi_sns.common.outbox import accept_activity
from tmi_sns.core.config import settings
from tmi_sns.core.errors import service_unavailable
from tmi_sns.modules.ads import token
from tmi_sns.modules.events.schemas import BatchResult, Event, EventBatch, SearchResultClicked
from tmi_sns.modules.search.tracking import read_result

MAX_AGE = timedelta(days=1)
# 만료 직전에 본 광고와 검색 결과도 모았다가 다시 보내는 시간(최대 95초)까지는 받는다.
TOKEN_GRACE = 120
# 나중에 더해 값이 없을 수 있는 필드
ADDED_FIELDS = ("feed_request_id", "from_impression_id", "started_at")


def _stamp(value: datetime) -> str:
    text = value.astimezone(UTC).replace(tzinfo=None).isoformat(timespec="milliseconds")
    return text + "Z"


def collect(
    batch: EventBatch,
    user_id: int | None,
    on_ad_click: Callable[[token.Impression], None] = lambda seen: None,
    *,
    db: Session | None = None,
) -> BatchResult:
    """형식이 맞는 이벤트를 수집한다. 글이 실제로 있는지는 받는 쪽이 확인한다.

    on_ad_click은 받아들인 광고 클릭마다 부른다. 화면이 같은 이벤트를 다시 보내면 또 부른다.
    """
    if settings.activity_outbox_enabled and db is None:
        raise service_unavailable()
    received = datetime.now(UTC)
    # 기기 시계가 틀릴 수 있어, 보낸 시각과 받은 시각의 차이만큼 옮긴다.
    skew = received - batch.sent_at
    accepted = 0
    for raw in batch.events:
        try:
            event = Event.validate_python(raw)
        except ValidationError:
            continue
        if not timedelta(0) <= batch.sent_at - event.occurred_at <= MAX_AGE:
            continue
        payload = event.payload.model_dump(mode="json")
        if started := getattr(event.payload, "started_at", None):
            # 사라진 시각과 똑같이 기기 시계를 바로잡는다. 앞뒤가 맞지 않으면 이 값만 버린다.
            fits = timedelta(0) <= event.occurred_at - started <= MAX_AGE
            payload["started_at"] = _stamp(started + skew) if fits else None
        for name in ADDED_FIELDS:
            # 빈 값도 보내지 않는다. 형식이 바뀌기 전의 컨슈머가 모르는 필드로 보고 격리한다.
            if payload.get(name, "") is None:
                del payload[name]
        if isinstance(event, SearchResultClicked):
            result = read_result(event.payload.result_token, user_id, batch.session_id, TOKEN_GRACE)
            if result is None:
                continue
            target = ("search_result", result.object_id)
            payload = result.model_dump(mode="json")
        elif signed := payload.pop("impression_token", None):
            seen = token.read(signed, user_id, TOKEN_GRACE)
            if seen is None:
                continue
            target = ("ad_creative", seen.creative_id)
            payload |= {
                "impression_id": seen.id,
                "creative_id": seen.creative_id,
                "campaign_id": seen.campaign_id,
            }
        else:
            target = ("post", event.payload.post_id)
        message = {
            "event_id": str(event.event_id),
            "event_type": event.event_type,
            "schema_version": 1,
            "occurred_at": _stamp(event.occurred_at + skew),
            "received_at": _stamp(received),
            "session_id": str(batch.session_id),
            "device": batch.device,
            "aggregate_type": target[0],
            "aggregate_id": target[1],
            "payload": payload | {"user_id": user_id},
        }
        try:
            saved = (
                accept_activity(db, message)
                if settings.activity_outbox_enabled and db is not None
                else publish(message, user_id)
            )
        except SQLAlchemyError:
            if db is not None:
                db.rollback()
            raise service_unavailable() from None
        if not saved:
            # 앞에서 수락한 이벤트는 같은 event_id로 다시 들어온다.
            raise service_unavailable()
        accepted += 1
        if event.event_type == "ad.clicked":
            on_ad_click(seen)
    return BatchResult(accepted=accepted, rejected=len(batch.events) - accepted)
