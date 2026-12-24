from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from pydantic import ValidationError

from tmi_sns.common.event_log import publish
from tmi_sns.core.errors import service_unavailable
from tmi_sns.modules.ads import token
from tmi_sns.modules.events.schemas import BatchResult, Event, EventBatch

MAX_AGE = timedelta(days=1)
# 만료 직전에 본 광고도 모았다가 다시 보내는 시간(최대 95초)까지는 받는다.
TOKEN_GRACE = 120


def _stamp(value: datetime) -> str:
    text = value.astimezone(UTC).replace(tzinfo=None).isoformat(timespec="milliseconds")
    return text + "Z"


def collect(
    batch: EventBatch,
    user_id: int | None,
    on_ad_click: Callable[[token.Impression], None] = lambda seen: None,
) -> BatchResult:
    """형식이 맞는 이벤트만 Kafka 전송 대기열에 넣는다. 글이 실제로 있는지는 받는 쪽이 확인한다.

    on_ad_click은 받아들인 광고 클릭마다 부른다. 화면이 같은 이벤트를 다시 보내면 또 부른다.
    """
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
        if signed := payload.pop("impression_token", None):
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
        if not publish(message, user_id):
            # 앞에서 넣은 것도 화면이 다시 보내지만, event_id가 같아 받는 쪽에서 걸러진다.
            raise service_unavailable()
        accepted += 1
        if event.event_type == "ad.clicked":
            on_ad_click(seen)
    return BatchResult(accepted=accepted, rejected=len(batch.events) - accepted)
