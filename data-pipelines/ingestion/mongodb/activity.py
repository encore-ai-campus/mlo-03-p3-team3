"""Kafka 행동 이벤트를 tmi.user_activities에 저장한다."""

import json
import logging
import math
import os
import re
import signal
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Event
from uuid import UUID

from bson.codec_options import CodecOptions
from bson.decimal128 import Decimal128
from jsonschema import Draft202012Validator, FormatChecker, validators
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

TOPIC = "tmi.activity.recorded.v1"
GROUP = "tmi-mongo-activity"
CONTRACTS = Path(__file__).resolve().parents[3] / "contracts/events"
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
    "video.watched",
)
FOLLOW_TYPES = {"follow.created", "follow.removed"}
IDENTITY_FIELDS = ("user_id", "event_type", "aggregate_type", "aggregate_id")
OPTIONAL_FIELDS = ("device", "session_id", "event_seq", "received_at")
UTC_MILLIS = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}\.[0-9]{3}Z")
logger = logging.getLogger(__name__)

# JSON Schema의 integer는 1.0도 허용한다. 실제 ID와 횟수는 JSON 정수 토큰이어야 한다.
WireValidator = validators.extend(
    Draft202012Validator,
    type_checker=Draft202012Validator.TYPE_CHECKER.redefine(
        "integer", lambda _checker, value: type(value) is int
    ),
)


def load_contracts() -> dict:
    contracts = {}
    for event_type in EVENT_TYPES:
        schema = json.loads((CONTRACTS / f"{event_type}.v1.json").read_text(encoding="utf-8"))
        WireValidator.check_schema(schema)
        payload_ref = schema["properties"]["payload"]["$ref"].split("/")[-1]
        contracts[event_type] = (
            WireValidator(schema, format_checker=FormatChecker(["uuid"])),
            schema["$defs"][payload_ref]["properties"],
        )
    return contracts


def unique_fields(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError
        result[key] = value
    return result


def finite_float(value):
    number = float(value)
    if not math.isfinite(number):
        raise ValueError
    return number


def decode(value) -> dict:
    if value is None:
        raise InvalidEvent("invalid_json")
    try:
        event = json.loads(
            value.decode("utf-8"),
            object_pairs_hook=unique_fields,
            parse_float=finite_float,
            parse_constant=finite_float,
        )
    except (ValueError, RecursionError):
        raise InvalidEvent("invalid_json") from None
    if not isinstance(event, dict):
        raise InvalidEvent("invalid_envelope")
    return event


def utc_date(value: str) -> datetime:
    if not UTC_MILLIS.fullmatch(value):
        raise InvalidEvent("invalid_date")
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        raise InvalidEvent("invalid_date") from None


def bson_id(value: int) -> Decimal128:
    if not 0 <= value < 2**64:
        raise InvalidEvent("invalid_id_range")
    return Decimal128(str(value))


def bson_payload_value(name, value):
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

    validator, payload_fields = contracts[event_type]
    # 추가 필드는 무시하고 계약이 허용하는 값만 저장한다.
    event = {name: event[name] for name in validator.schema["properties"] if name in event}
    if isinstance(event.get("payload"), dict):
        event["payload"] = {
            name: event["payload"][name] for name in payload_fields if name in event["payload"]
        }
    if not validator.is_valid(event):
        raise InvalidEvent("invalid_contract")

    for name in ("event_type", "schema_version"):
        values = [value for field, value in message.headers() or () if field == name]
        if values and values != [str(event[name]).encode()]:
            raise InvalidEvent("invalid_headers")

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
    except Exception:
        # 라이브러리 예외에는 접속 주소나 레코드 값이 포함될 수 있다.
        logger.error(
            "행동 이벤트 컨슈머가 중단됐습니다. 접속 설정과 Kafka·MongoDB 상태를 확인하세요."
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
