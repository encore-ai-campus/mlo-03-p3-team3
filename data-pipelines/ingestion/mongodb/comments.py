"""Kafka 댓글 이벤트를 tmi.comments의 최신 상태로 적재한다."""

from datetime import UTC
from uuid import UUID

from bson.codec_options import CodecOptions
from bson.decimal128 import Decimal128
from pymongo import ReadPreference, ReturnDocument
from pymongo.errors import AutoReconnect, DuplicateKeyError
from pymongo.write_concern import WriteConcern

from .consumer import InvalidEvent, serve
from .event_wire import bson_id, load_contracts, read_event, utc_date

TOPIC = "tmi.comments.changed.v1"
GROUP = "tmi-mongo-comments"
EVENT_STATUS = {
    "comment.created": "active",
    "comment.updated": "active",
    "comment.hidden": "hidden",
    "comment.restored": "active",
    "comment.deleted": "deleted",
    "comment.captured": None,
}
STATUSES = {"active", "hidden", "deleted"}


def comment_document(message, contracts) -> dict | None:
    event = read_event(message, contracts, 2)
    if event is None:
        return None
    event_type = event["event_type"]
    payload = event["payload"]
    comment_id = payload["comment_id"]
    parent_id = payload["parent_id"]
    if event["aggregate_id"] != comment_id:
        raise InvalidEvent("invalid_aggregate_id")
    if parent_id == comment_id:
        raise InvalidEvent("invalid_parent_id")
    if message.key() != str(payload["post_id"]).encode("ascii"):
        raise InvalidEvent("invalid_key")

    status = payload["status"]
    expected_status = EVENT_STATUS[event_type]
    if status not in STATUSES or (expected_status is not None and status != expected_status):
        raise InvalidEvent("invalid_status")
    content = payload["content"]
    if status == "active":
        if content is None or len(content) > 500:
            raise InvalidEvent("invalid_content")
        try:
            content.encode("utf-8")
        except UnicodeEncodeError:
            raise InvalidEvent("invalid_content") from None
    elif content is not None:
        raise InvalidEvent("invalid_content")
    if not 1 <= payload["version"] < 2**31:
        raise InvalidEvent("invalid_comment_version")

    return {
        "_id": bson_id(comment_id),
        "post_id": bson_id(payload["post_id"]),
        "parent_id": None if parent_id is None else bson_id(parent_id),
        "author_id": bson_id(payload["author_id"]),
        "status": status,
        "content": content,
        "version": payload["version"],
        "event_seq": bson_id(event["event_seq"]),
        "created_at": utc_date(payload["created_at"]),
        "updated_at": utc_date(payload["updated_at"]),
        "event_id": str(UUID(event["event_id"])),
        "event_type": event_type,
        "occurred_at": utc_date(event["occurred_at"]),
    }


class CommentStore:
    def __init__(self, collection):
        self.collection = collection
        self.contracts = load_contracts(EVENT_STATUS, 2)

    def __call__(self, message) -> None:
        document = comment_document(message, self.contracts)
        if document is None:
            return
        selector = {"_id": document["_id"]}
        seq = document["event_seq"]
        # 순번 비교와 교체를 한 번에 수행하고 같은 시점의 이전 문서를 돌려받는다.
        update = [
            {
                "$replaceWith": {
                    "$cond": [
                        {"$lt": [{"$ifNull": ["$event_seq", Decimal128("-1")]}, seq]},
                        {"$literal": document},
                        "$$ROOT",
                    ]
                }
            }
        ]
        try:
            previous = self.collection.find_one_and_update(
                selector, update, upsert=True, return_document=ReturnDocument.BEFORE
            )
        except DuplicateKeyError as exc:
            if (exc.details or {}).get("keyPattern") != {"_id": 1}:
                raise
            # 다른 쓰기가 먼저 삽입했다. 같은 원자 비교를 기존 문서에 다시 적용한다.
            previous = self.collection.find_one_and_update(
                selector, update, return_document=ReturnDocument.BEFORE
            )
            if previous is None:
                raise AutoReconnect("댓글의 기존 문서를 확인하지 못했습니다.") from None

        if previous is not None and previous.get("event_seq") == seq and previous != document:
            raise InvalidEvent("event_seq_conflict")


def comments_collection(client):
    return client["tmi"].get_collection(
        "comments",
        codec_options=CodecOptions(tz_aware=True, tzinfo=UTC),
        read_preference=ReadPreference.PRIMARY,
        write_concern=WriteConcern(w="majority", j=True),
    )


def main() -> int:
    return serve("댓글", GROUP, TOPIC, lambda client: CommentStore(comments_collection(client)))


if __name__ == "__main__":
    raise SystemExit(main())
