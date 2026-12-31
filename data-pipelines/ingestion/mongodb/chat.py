"""Kafka 채팅 메시지의 최신 상태를 tmi.chat_messages에 저장한다."""

from datetime import UTC
from uuid import UUID

from bson.codec_options import CodecOptions
from pymongo import ReadPreference, ReturnDocument
from pymongo.errors import AutoReconnect, DuplicateKeyError
from pymongo.read_concern import ReadConcern
from pymongo.write_concern import WriteConcern

from .consumer import InvalidEvent, serve
from .event_wire import bson_id, read_event, utc_date
from .event_wire import load_contracts as load_event_contracts

TOPIC = "tmi.chat.changed.v1"
GROUP = "tmi-mongo-chat"
EVENT_TYPES = ("message.created", "message.updated", "message.deleted", "message.captured")
ROOM_SEQ_INDEX = {"room_id": 1, "seq": 1}
EVENT_METADATA = ("event_id", "event_type", "occurred_at")


def load_contracts() -> dict:
    return load_event_contracts(EVENT_TYPES, 1)


def chat_document(message, contracts) -> dict | None:
    event = read_event(message, contracts, 1)
    if event is None:
        return None
    event_type = event["event_type"]
    payload = event["payload"]
    if payload["message_id"] != event["aggregate_id"]:
        raise InvalidEvent("aggregate_id_mismatch")
    if message.key() != str(payload["room_id"]).encode("ascii"):
        raise InvalidEvent("invalid_key")

    deleted = payload["message_type"] == "deleted"
    if event_type != "message.captured" and deleted != (event_type == "message.deleted"):
        raise InvalidEvent("invalid_deleted_state")
    if deleted and (payload["body"] is not None or payload["ref_id"] is not None):
        raise InvalidEvent("invalid_deleted_state")

    try:
        payload["message_type"].encode("utf-8")
        if payload["body"] is not None:
            payload["body"].encode("utf-8")
    except UnicodeEncodeError:
        raise InvalidEvent("invalid_text") from None

    return {
        "_id": bson_id(payload["message_id"]),
        "room_id": bson_id(payload["room_id"]),
        "seq": bson_id(payload["seq"]),
        "sender_id": bson_id(payload["sender_id"]),
        "message_type": payload["message_type"],
        "body": payload["body"],
        "ref_id": None if payload["ref_id"] is None else bson_id(payload["ref_id"]),
        "reply_to_id": None if payload["reply_to_id"] is None else bson_id(payload["reply_to_id"]),
        "created_at": utc_date(payload["created_at"]),
        "event_seq": bson_id(event["event_seq"]),
        "event_id": str(UUID(event["event_id"])),
        "event_type": event_type,
        "occurred_at": utc_date(event["occurred_at"]),
    }


class ChatStore:
    def __init__(self, collection):
        self.collection = collection
        self.contracts = load_contracts()

    def __call__(self, message) -> None:
        document = chat_document(message, self.contracts)
        if document is None:
            return

        # 갱신의 이전 이미지를 받아 같은 순번의 비교도 해당 쓰기 시점에 고정한다.
        newer = {"$lt": [{"$ifNull": ["$event_seq", -1]}, document["event_seq"]]}
        update = [{"$replaceWith": {"$cond": [newer, {"$literal": document}, "$$ROOT"]}}]
        try:
            previous = self.collection.find_one_and_update(
                {"_id": document["_id"]}, update, upsert=True, return_document=ReturnDocument.BEFORE
            )
        except DuplicateKeyError as exc:
            pattern = (exc.details or {}).get("keyPattern")
            if pattern == ROOM_SEQ_INDEX:
                # 동시 최초 삽입도 복합 인덱스 오류로 보고될 수 있어 소유자를 확인한다.
                owner = self.collection.find_one(
                    {"room_id": document["room_id"], "seq": document["seq"]}, {"_id": 1}
                )
                if owner is not None and owner["_id"] != document["_id"]:
                    raise InvalidEvent("room_seq_conflict") from None
            elif pattern != {"_id": 1}:
                raise
            # 공통 루프가 커밋을 보류하고 같은 원자 연산을 다시 수행한다.
            raise AutoReconnect("동시 삽입 이후 메시지를 다시 확인합니다.") from None

        # 미리 적재된 문서에 이벤트 메타데이터가 없으면 메시지 상태만 비교한다.
        if (
            previous is not None
            and previous.get("event_seq") == document["event_seq"]
            and any(
                previous.get(name) != value or name not in previous
                for name, value in document.items()
                if name not in EVENT_METADATA or name in previous
            )
        ):
            raise InvalidEvent("event_seq_conflict")


def chat_collection(client):
    return client["tmi"].get_collection(
        "chat_messages",
        codec_options=CodecOptions(tz_aware=True, tzinfo=UTC),
        read_preference=ReadPreference.PRIMARY,
        read_concern=ReadConcern("majority"),
        write_concern=WriteConcern(w="majority", j=True),
    )


def main() -> int:
    return serve("채팅", GROUP, TOPIC, lambda client: ChatStore(chat_collection(client)))


if __name__ == "__main__":
    raise SystemExit(main())
