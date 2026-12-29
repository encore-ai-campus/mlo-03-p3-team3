"""contracts/events의 형식 파일과 예시 메시지 (#239)."""

import json
from copy import deepcopy

import pytest

from tests.contracts import EXAMPLES, FOLDER, name_of, problems
from tmi_sns.common.outbox import _FORBIDDEN_KEYS
from tmi_sns.modules.events import contracts

NAMES = sorted(path.stem for path in FOLDER.glob("*.json"))


def example(name: str) -> dict:
    return json.loads((EXAMPLES / f"{name}.json").read_text(encoding="utf-8"))


def test_every_format_has_code_and_example():
    """형식·코드·예시 가운데 하나만 있으면 받는 쪽이 헷갈린다."""
    assert NAMES == sorted(path.stem for path in contracts.files(FOLDER))
    assert NAMES == sorted(path.stem for path in EXAMPLES.glob("*.json"))


@pytest.mark.parametrize("name", NAMES)
def test_example_follows_format(name):
    message = example(name)
    assert name_of(message) == name
    assert problems(message) == []


@pytest.mark.parametrize("name", NAMES)
def test_format_has_no_private_fields(name):
    schema = json.loads((FOLDER / f"{name}.json").read_text(encoding="utf-8"))
    for definition in [schema, *schema["$defs"].values()]:
        assert not _FORBIDDEN_KEYS & definition.get("properties", {}).keys()


def test_wrong_messages_are_caught():
    good = example("post.created.v2")

    def changed(**values) -> dict:
        return deepcopy(good) | values

    bad = {
        "없는 이벤트": changed(event_type="post.liked"),
        "없는 버전": changed(schema_version=9),
        "번호가 UUID가 아님": changed(event_id="1"),
        "밀리초 없는 시각": changed(occurred_at="2026-12-23T02:05:07Z"),
        "UTC가 아닌 시각": changed(occurred_at="2026-12-23T11:05:07.123+09:00"),
        "다른 대상": changed(aggregate_type="comment"),
        "모르는 공통 필드": changed(user_agent="x"),
        "내용이 비어 있음": changed(payload={}),
        "모르는 내용 필드": changed(payload=good["payload"] | {"email": "a@example.com"}),
        "글자로 된 번호": changed(payload=good["payload"] | {"post_id": "50605"}),
        "순서 번호 없음": {k: v for k, v in good.items() if k != "event_seq"},
    }
    for reason, message in bad.items():
        assert problems(message), reason
    # 오류에는 어디가 틀렸는지만 적고 내용은 남기지 않는다.
    text = " ".join(problems(changed(payload=good["payload"] | {"title": 1, "content": 2})))
    assert "$.payload.title" in text and good["payload"]["title"] not in text
