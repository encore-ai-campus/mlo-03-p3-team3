"""Kafka 행동 이벤트를 tmi.user_activities에 저장한다."""

import logging
import os
import signal
from datetime import UTC, datetime, timedelta
from threading import Event
from uuid import UUID

from bson.codec_options import CodecOptions
from pymongo import MongoClient, ReadPreference
from pymongo.errors import AutoReconnect, DuplicateKeyError
from pymongo.read_concern import ReadConcern
from pymongo.write_concern import WriteConcern

from .consumer import (
    ConsumerError,
    InvalidEvent,
    consumer_client,
    kafka_config,
    quarantine_client,
    run,
)
from .event_wire import bson_id, decode, utc_date, validate_contract
from .event_wire import load_contracts as load_event_contracts

TOPIC = "tmi.activity.recorded.v1"
GROUP = "tmi-mongo-activity"
RETENTION = timedelta(days=30)
EVENT_TYPES = (
    "ad.clicked",
    "ad.exposed",
    "ad.hidden",
    "ad.served",
    "ad.viewed",
    "bookmark.added",
    "bookmark.removed",
    "follow.created",
    "follow.removed",
    "like.added",
    "like.removed",
    "post.exposed",
    "post.viewed",
    "search.completed",
    "search.refined",
    "search.result_clicked",
    "search.served",
    "video.watched",
)
FOLLOW_TYPES = {"follow.created", "follow.removed"}
IDENTITY_FIELDS = ("user_id", "event_type", "aggregate_type", "aggregate_id")
OPTIONAL_FIELDS = ("device", "session_id", "event_seq", "received_at")
logger = logging.getLogger(__name__)


def load_contracts() -> dict:
    return load_event_contracts(EVENT_TYPES, 1)


def bson_payload_value(name, value):
    if name == "post_ids":
        return [bson_id(post_id) for post_id in value]
    if name.endswith("_id") and value is not None:
        return bson_id(value) if type(value) is int else str(UUID(value))
    if type(value) is int and not -(2**63) <= value < 2**63:
        raise InvalidEvent("invalid_integer_range")
    return value


def activity_document(message, contracts) -> dict | None:
    event = decode(message.value())
    event_type = event.get("event_type")
    if not isinstance(event_type, str) or not event_type:
        raise InvalidEvent("invalid_envelope")
    if event_type not in contracts:
        return None
    if type(event.get("schema_version")) is not int or event["schema_version"] != 1:
        raise InvalidEvent("unsupported_schema_version")

    event = validate_contract(message, event, contracts[event_type])

    payload = event["payload"]
    actor = payload["follower_id"] if event_type in FOLLOW_TYPES else payload.pop("user_id")
    if message.key() != (None if actor is None else str(actor).encode("ascii")):
        raise InvalidEvent("invalid_key")

    document = {
        "_id": str(UUID(event["event_id"])),
        "event_type": event_type,
        "schema_version": event["schema_version"],
        "user_id": None if actor is None else bson_id(actor),
        "aggregate_type": event["aggregate_type"],
        "aggregate_id": bson_id(event["aggregate_id"]),
        "occurred_at": utc_date(event["occurred_at"]),
        "payload": {name: bson_payload_value(name, value) for name, value in payload.items()},
    }
    for name in OPTIONAL_FIELDS:
        if name in event:
            document[name] = event[name]
    if "event_seq" in document:
        document["event_seq"] = bson_id(document["event_seq"])
    if "received_at" in document:
        document["received_at"] = utc_date(document["received_at"])
    if "session_id" in document:
        document["session_id"] = str(UUID(document["session_id"]))
    try:
        document["expires_at"] = document.get("received_at", document["occurred_at"]) + RETENTION
    except OverflowError:
        raise InvalidEvent("invalid_date") from None
    return document


def identity(document: dict) -> tuple:
    if document["event_type"] == "search.served":
        # 같은 검색에서도 목록과 순위가 바뀌면 다른 응답이다.
        return (*(document[name] for name in IDENTITY_FIELDS), document["payload"])
    targets = {name: value for name, value in document["payload"].items() if name.endswith("_id")}
    return (*(document[name] for name in IDENTITY_FIELDS), targets)


class ActivityStore:
    def __init__(self, collection):
        self.collection = collection
        self.contracts = load_contracts()

    def __call__(self, message) -> None:
        document = activity_document(message, self.contracts)
        if document is None or document["expires_at"] <= datetime.now(UTC):
            return
        try:
            self.collection.insert_one(document)
        except DuplicateKeyError as exc:
            if (exc.details or {}).get("keyPattern") != {"_id": 1}:
                raise
            existing = self.collection.find_one({"_id": document["_id"]})
            if existing is None:
                # 이전 쓰기의 확인이 지연됐거나 TTL 삭제가 겹쳤을 수 있다.
                raise AutoReconnect("기존 문서를 확인하지 못했습니다.") from None
            if identity(existing) != identity(document):
                raise InvalidEvent("event_id_conflict") from None


def activity_collection(client):
    return client["tmi"].get_collection(
        "user_activities",
        codec_options=CodecOptions(tz_aware=True, tzinfo=UTC),
        read_preference=ReadPreference.PRIMARY,
        read_concern=ReadConcern("majority"),
        write_concern=WriteConcern(w="majority", j=True),
    )


def main() -> int:
    logging.basicConfig(level=logging.INFO)
    stopping = Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stopping.set())
    uri = os.environ.get("MONGODB_URI")
    if not uri:
        logger.error("MONGODB_URI 환경변수가 필요합니다.")
        return 1
    try:
        config = kafka_config()
        with MongoClient(uri, timeoutMS=3_000) as client:
            store = ActivityStore(activity_collection(client))
            producer = quarantine_client(config)
            run(consumer_client(config, GROUP), producer, TOPIC, store, stopping.is_set)
    except ConsumerError as exc:
        logger.error("%s", exc)
        return 1
    except Exception:  # noqa: BLE001
        # 라이브러리 예외에는 접속 주소나 레코드 값이 포함될 수 있다.
        logger.error(
            "행동 이벤트 컨슈머가 중단됐습니다. 접속 설정과 Kafka·MongoDB 상태를 확인하세요."
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
