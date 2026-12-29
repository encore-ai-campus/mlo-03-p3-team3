"""Debezium 변환기의 기준 바이트(infra/debezium/src/test/resources/tmi/wire-cases.json).

Java 테스트(OutboxWireTest)는 같은 파일과 바이트 단위로 비교한다. 여기서는 그 기준이 Python 발행기와
FastAPI 직접 발행이 실제로 보내던 값과 같은지 확인한다.
"""

import importlib.util
import json
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[4]
CASES = json.loads(
    (ROOT / "infra/debezium/src/test/resources/tmi/wire-cases.json").read_text(encoding="utf-8")
)
spec = importlib.util.spec_from_file_location(
    "outbox_publisher_cases", ROOT / "data-pipelines/ingestion/kafka/publisher.py"
)
publisher = importlib.util.module_from_spec(spec)
spec.loader.exec_module(publisher)


def dumps(value) -> str:
    # 세 백엔드의 db/session.py json_serializer와 같다.
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


@pytest.mark.parametrize("case", CASES, ids=[case["name"] for case in CASES])
def test_cases_are_what_python_sent(case):
    stored = case["row"]
    payload = json.loads(stored["payload"])
    assert dumps(payload) == stored["payload"]  # DB에 저장되는 표기
    row = SimpleNamespace(
        id=int(stored["id"]),
        event_id=stored["event_id"],
        event_type=stored["event_type"],
        schema_version=stored["schema_version"],
        aggregate_type=stored["aggregate_type"],
        aggregate_id=int(stored["aggregate_id"]),
        payload=payload,
        occurred_at=datetime.fromtimestamp(stored["occurred_at_ms"] / 1000, UTC).replace(
            tzinfo=None
        ),
    )
    expected = case["expected"]
    if expected is None:
        assert publisher.skipped(row) is not None
        return
    assert publisher.skipped(row) is None
    message = publisher.message(row)
    assert message["topic"] == expected["topic"]
    assert message["key"] == expected["key"]
    assert message["headers"] == expected["headers"]
    assert message["value"] == expected["value"].encode()
    if activity := payload.get("activity_event"):
        # FastAPI 직접 발행(common/event_log.py KafkaSink.send)과 같은 값과 키
        user = activity["payload"]["user_id"]
        assert expected["value"] == dumps(activity)
        assert expected["key"] == (None if user is None else str(user))
        assert expected["topic"] == "tmi.activity.recorded.v1"


def test_cases_cover_every_contract():
    from tmi_sns.modules.events.contracts import LOGGED_EVENTS, OUTBOX_EVENTS
    from tmi_sns.modules.events.schemas import EVENT_TYPES

    covered = {case["row"]["event_type"].split(".")[0] for case in CASES}
    named = {case["row"]["event_type"] for case in CASES}
    for name, *_ in OUTBOX_EVENTS:
        assert name.split(".")[0] in covered, name
    for name, *_ in LOGGED_EVENTS:
        assert name in named, name
    for model in EVENT_TYPES:
        name = model.model_fields["event_type"].annotation.__args__[0]
        assert name in named, name
