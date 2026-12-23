"""이벤트의 형식 파일을 만든다. 형식을 바꾸면 backend에서 다시 실행한다.

python -m app.modules.events.contracts
"""

import json
from datetime import datetime
from pathlib import Path
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel

from app.modules.chat.events import MessagePayload
from app.modules.events.schemas import EVENT_TYPES, Strict, contract
from app.modules.posts.events import (
    SCHEMA_VERSION,
    BookmarkPayload,
    CommentPayload,
    PostPayload,
)

FOLDER = Path(__file__).resolve().parents[4] / "contracts/events"

# Outbox에 남기는 이벤트: (이름, 버전, 대상, 내용)
OUTBOX_EVENTS = (
    *(
        (f"{target}.{action}", SCHEMA_VERSION, target, payload)
        for target, payload in (("post", PostPayload), ("comment", CommentPayload))
        for action in ("created", "updated", "hidden", "restored", "deleted")
    ),
    *((f"bookmark.{action}", 1, "post", BookmarkPayload) for action in ("added", "removed")),
    *(
        (f"message.{action}", 1, "message", MessagePayload)
        for action in ("created", "updated", "deleted")
    ),
)


def outbox_contract(
    name: str, version: int, target: str, payload_type: type[BaseModel]
) -> dict[str, Any]:
    """발행기가 Outbox 한 행을 Kafka로 보낼 때의 형식."""

    class Message(Strict):
        event_id: UUID
        event_seq: int
        event_type: Literal[name]
        schema_version: Literal[version]
        occurred_at: datetime
        aggregate_type: Literal[target]
        aggregate_id: int
        payload: payload_type

    return (
        {"$schema": "https://json-schema.org/draft/2020-12/schema"}
        | Message.model_json_schema(mode="serialization")
        | {"title": f"{name} v{version}"}
    )


def files() -> dict[Path, str]:
    schemas = [contract(model) for model in EVENT_TYPES]
    schemas += [outbox_contract(*event) for event in OUTBOX_EVENTS]
    result = {}
    for schema in schemas:
        path = FOLDER / f"{schema['title'].replace(' ', '.')}.json"
        result[path] = json.dumps(schema, ensure_ascii=False, indent=2) + "\n"
    return result


if __name__ == "__main__":
    for path, text in files().items():
        path.write_text(text, encoding="utf-8", newline="\n")
        print(path.name)
