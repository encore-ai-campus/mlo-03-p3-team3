"""Kafka JSON 계약 검증과 MongoDB의 공통 BSON 변환."""

import json
import math
import re
from datetime import datetime
from pathlib import Path

from bson.decimal128 import Decimal128
from jsonschema import Draft202012Validator, FormatChecker, validators

from .consumer import InvalidEvent

CONTRACTS = Path(__file__).resolve().parents[3] / "contracts/events"
UTC_MILLIS = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}\.[0-9]{3}Z")


# JSON Schema의 integer는 1.0도 허용한다. 실제 ID와 횟수는 JSON 정수 토큰이어야 한다.
WireValidator = validators.extend(
    Draft202012Validator,
    type_checker=Draft202012Validator.TYPE_CHECKER.redefine(
        "integer", lambda _checker, value: type(value) is int
    ),
)


def load_contracts(event_types, version: int) -> dict:
    contracts = {}
    for event_type in event_types:
        schema = json.loads(
            (CONTRACTS / f"{event_type}.v{version}.json").read_text(encoding="utf-8")
        )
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


def validate_contract(message, event: dict, contract) -> dict:
    validator, payload_fields = contract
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

    return event


def read_event(message, contracts, version: int) -> dict | None:
    """계약을 확인한 이벤트. 이 컨슈머가 다루지 않는 유형이면 None이다."""
    event = decode(message.value())
    event_type = event.get("event_type")
    if not isinstance(event_type, str) or not event_type:
        raise InvalidEvent("invalid_envelope")
    if event_type not in contracts:
        return None
    if type(event.get("schema_version")) is not int or event["schema_version"] != version:
        raise InvalidEvent("unsupported_schema_version")
    return validate_contract(message, event, contracts[event_type])
