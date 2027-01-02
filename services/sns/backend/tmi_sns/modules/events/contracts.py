"""이벤트의 형식 파일을 만든다. 형식을 바꾸면 backend에서 다시 실행한다.

python -m tmi_sns.modules.events.contracts ../../../contracts/events
"""

import argparse
import json
from datetime import datetime
from pathlib import Path
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel

from tmi_sns.modules.chat.events import MessagePayload
from tmi_sns.modules.events.payloads import (
    AccountPayload,
    ActionPayload,
    AdHiddenPayload,
    AdServedPayload,
    AppealPayload,
    BlockPayload,
    FeedServedPayload,
    FollowPayload,
    InterestRestoredPayload,
    LikeAddedPayload,
    LikePayload,
    NotInterestedPayload,
    ReportPayload,
    SearchPayload,
    SearchRefinedPayload,
    SearchServedPayload,
)
from tmi_sns.modules.events.schemas import EVENT_TYPES, Strict, contract
from tmi_sns.modules.posts.events import (
    SCHEMA_VERSION,
    BookmarkAddedPayload,
    BookmarkPayload,
    CommentCreatedPayload,
    CommentPayload,
    PostPayload,
    RepostAddedPayload,
    RepostPayload,
)

# Outbox에 남기는 이벤트: (이름, 버전, 대상, 내용)
OUTBOX_EVENTS = (
    *(
        (f"{target}.{action}", SCHEMA_VERSION, target, made if action == "created" else payload)
        for target, made, payload in (
            ("post", PostPayload, PostPayload),
            ("comment", CommentCreatedPayload, CommentPayload),
        )
        # captured는 이미 있는 것을 처음 옮길 때 쓴다(#247).
        for action in ("created", "updated", "hidden", "restored", "deleted", "captured")
    ),
    ("bookmark.added", 1, "post", BookmarkAddedPayload),
    ("bookmark.removed", 1, "post", BookmarkPayload),
    ("repost.added", 1, "post", RepostAddedPayload),
    ("repost.removed", 1, "post", RepostPayload),
    *(
        (f"message.{action}", 1, "message", MessagePayload)
        for action in ("created", "updated", "deleted", "captured")
    ),
    ("like.added", 1, "post", LikeAddedPayload),
    ("like.removed", 1, "post", LikePayload),
    *((f"follow.{action}", 1, "user", FollowPayload) for action in ("created", "removed")),
    *((f"block.{action}", 1, "user", BlockPayload) for action in ("created", "removed")),
    *(
        (f"account.{action}", 1, "user", AccountPayload)
        for action in ("created", "withdrawn", "nickname_changed")
    ),
    ("report.created", 1, "report", ReportPayload),
    ("moderation.action_applied", 1, "moderation_action", ActionPayload),
    ("moderation.appealed", 1, "appeal", AppealPayload),
)

# 서버가 Outbox를 거치지 않고 바로 보내는 이벤트(common/event_log.py)
LOGGED_EVENTS = (
    ("search.completed", 1, "search_keyword", SearchPayload),
    ("search.refined", 1, "search_keyword", SearchRefinedPayload),
    ("search.served", 1, "search", SearchServedPayload),
    ("ad.served", 1, "ad_creative", AdServedPayload),
    ("ad.hidden", 1, "ad_creative", AdHiddenPayload),
    ("feed.served", 1, "feed", FeedServedPayload),
    ("post.not_interested", 1, "post", NotInterestedPayload),
    ("post.interest_restored", 1, "post", InterestRestoredPayload),
)


def _schema(message: type[BaseModel], name: str, version: int) -> dict[str, Any]:
    return (
        {"$schema": "https://json-schema.org/draft/2020-12/schema"}
        | message.model_json_schema(mode="serialization")
        | {"title": f"{name} v{version}"}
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

    return _schema(Message, name, version)


def logged_contract(
    name: str, version: int, target: str, payload_type: type[BaseModel]
) -> dict[str, Any]:
    """log_event()가 보내는 형식. 순서를 정하는 event_seq가 없고 받은 시각이 있다."""

    class Message(Strict):
        event_id: UUID
        event_type: Literal[name]
        schema_version: Literal[version]
        occurred_at: datetime
        received_at: datetime
        aggregate_type: Literal[target]
        aggregate_id: int
        payload: payload_type

    return _schema(Message, name, version)


def files(folder: Path) -> dict[Path, str]:
    schemas = [contract(model) for model in EVENT_TYPES]
    schemas += [outbox_contract(*event) for event in OUTBOX_EVENTS]
    schemas += [logged_contract(*event) for event in LOGGED_EVENTS]
    result = {}
    for schema in schemas:
        path = folder / f"{schema['title'].replace(' ', '.')}.json"
        result[path] = json.dumps(schema, ensure_ascii=False, indent=2) + "\n"
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="이벤트 계약 파일을 갱신합니다.")
    parser.add_argument("folder", type=Path, help="기존 contracts/events 디렉터리")
    folder = parser.parse_args().folder
    for path, text in files(folder).items():
        path.write_text(text, encoding="utf-8", newline="\n")
        print(path.name)
