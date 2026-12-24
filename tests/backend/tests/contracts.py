"""이벤트를 contracts/events의 형식 파일로 검사한다 (#239)."""

import json
import re
from functools import cache
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator, FormatChecker

FOLDER = Path(__file__).resolve().parents[3] / "contracts/events"
EXAMPLES = FOLDER / "examples"

formats = FormatChecker(["uuid"])


@formats.checks("date-time")
def _utc_millis(value: Any) -> bool:
    """명세 §3: UTC, 밀리초. 모양이 여러 가지면 받는 쪽이 문자열로 비교하지 못한다."""
    return not isinstance(value, str) or bool(
        re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}Z", value)
    )


@cache
def _validator(name: str) -> Draft202012Validator | None:
    path = FOLDER / f"{name}.json"
    if not path.exists():
        return None
    schema = json.loads(path.read_text(encoding="utf-8"))
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema, format_checker=formats)


def name_of(message: dict) -> str:
    return f"{message.get('event_type')}.v{message.get('schema_version')}"


def problems(message: dict) -> list[str]:
    """형식에 맞으면 빈 목록. 값은 보여 주지 않고 어디가 틀렸는지만 적는다."""
    name = name_of(message)
    validator = _validator(name)
    if validator is None:
        return [f"{name}: 형식 파일이 없다"]
    # DB와 Kafka에는 JSON으로 저장되므로 그 모양으로 바꿔서 본다.
    sent = json.loads(json.dumps(message, ensure_ascii=False))
    return [
        f"{name}: {error.json_path} {error.validator} {error.validator_value}"
        for error in validator.iter_errors(sent)
    ]
