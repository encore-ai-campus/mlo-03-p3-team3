import unittest
from datetime import UTC, datetime
from unittest.mock import Mock

from bson import BSON, Decimal128
from mongodb.chat import (
    EVENT_METADATA,
    EVENT_TYPES,
    TOPIC,
    ChatStore,
    chat_document,
    load_contracts,
)
from mongodb.consumer import InvalidEvent
from pymongo import ReturnDocument
from pymongo.errors import AutoReconnect, DuplicateKeyError
from test_activity import MAX_ID, example, record


def chat_record(event, *, key=..., **kwargs):
    if key is ...:
        key = str(event["payload"]["room_id"]).encode("ascii")
    message = record(event, key=key, **kwargs)
    message.topic.return_value = TOPIC
    return message


class ChatTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.contracts = load_contracts()

    def parse(self, event, **kwargs):
        return chat_document(chat_record(event, **kwargs), self.contracts)

    def test_chat_contract_examples(self):
        for event_type in EVENT_TYPES:
            with self.subTest(event_type=event_type):
                event = example(event_type)
                document = self.parse(event)
                BSON.encode(document)
                self.assertEqual(document["event_type"], event_type)
                self.assertEqual(document["body"], event["payload"]["body"])

    def test_uint64_fields_utc_dates_and_ignored_fields(self):
        event = example("message.created")
        numbers = {
            "message_id": MAX_ID,
            "room_id": MAX_ID - 1,
            "seq": MAX_ID - 2,
            "sender_id": MAX_ID - 3,
            "ref_id": MAX_ID - 4,
            "reply_to_id": MAX_ID - 5,
        }
        event.update(aggregate_id=MAX_ID, event_seq=MAX_ID, unknown="synthetic")
        event["payload"].update(numbers, unknown="synthetic", body="$seq")
        document = self.parse(event)
        for field, number in numbers.items():
            self.assertEqual(
                document["_id" if field == "message_id" else field], Decimal128(str(number))
            )
        self.assertEqual(document["event_seq"], Decimal128(str(MAX_ID)))
        self.assertEqual(
            document["created_at"], datetime(2026, 12, 23, 1, 29, 26, 636000, tzinfo=UTC)
        )
        self.assertEqual(
            document["occurred_at"], datetime(2026, 12, 23, 2, 5, 7, 123000, tzinfo=UTC)
        )
        self.assertEqual(document["body"], "$seq")
        self.assertNotIn("unknown", document)
        self.assertIsNone(self.parse(event | {"event_type": "message.future"}))

    def test_invalid_metadata_and_payload(self):
        event = example("message.created")
        cases = (
            ({"aggregate_id": 999}, "aggregate_id_mismatch"),
            ({"schema_version": True}, "unsupported_schema_version"),
            ({"event_id": "synthetic"}, "invalid_contract"),
            ({"event_seq": MAX_ID + 1}, "invalid_id_range"),
            ({"event_seq": float(1)}, "invalid_contract"),
            ({"occurred_at": "2026-12-23T00:00:00"}, "invalid_date"),
        )
        for fields, reason in cases:
            with self.subTest(fields=fields), self.assertRaisesRegex(InvalidEvent, f"^{reason}$"):
                self.parse(event | fields)
        for fields, reason in (
            ({"seq": -1}, "invalid_id_range"),
            ({"seq": True}, "invalid_contract"),
            ({"created_at": "2026-02-31T00:00:00.000Z"}, "invalid_date"),
            ({"body": "\ud800"}, "invalid_text"),
        ):
            with self.subTest(fields=fields), self.assertRaisesRegex(InvalidEvent, f"^{reason}$"):
                self.parse(event | {"payload": event["payload"] | fields})
        with self.assertRaisesRegex(InvalidEvent, "^invalid_key$"):
            self.parse(event, key=b"07")
        message = chat_record(event)
        message.headers.return_value = [("event_type", b"message.deleted")]
        with self.assertRaisesRegex(InvalidEvent, "^invalid_headers$"):
            chat_document(message, self.contracts)

    def test_deleted_capture_preserves_reply_and_rejects_retained_content(self):
        event = example("message.deleted")
        event["payload"]["reply_to_id"] = 35
        captured = self.parse(event | {"event_type": "message.captured"})
        self.assertEqual(captured["message_type"], "deleted")
        self.assertEqual(captured["reply_to_id"], Decimal128("35"))
        self.assertEqual(captured["seq"], Decimal128("12"))
        self.assertIsNone(captured["body"])
        self.assertIsNone(captured["ref_id"])
        for fields in ({"body": "$seq"}, {"ref_id": 1}, {"message_type": "text"}):
            with (
                self.subTest(fields=fields),
                self.assertRaisesRegex(InvalidEvent, "^invalid_deleted_state$"),
            ):
                self.parse(event | {"payload": event["payload"] | fields})

    def test_atomic_upsert_and_same_sequence_conflict_from_preimage(self):
        collection = Mock()
        store = ChatStore(collection)
        event = example("message.created")
        event["payload"]["body"] = "$$ROOT"
        document = self.parse(event)
        collection.find_one_and_update.return_value = None
        store(chat_record(event))
        args, kwargs = collection.find_one_and_update.call_args
        self.assertEqual(args[0], {"_id": document["_id"]})
        condition, newer, existing = args[1][0]["$replaceWith"]["$cond"]
        self.assertEqual(
            condition, {"$lt": [{"$ifNull": ["$event_seq", -1]}, document["event_seq"]]}
        )
        self.assertEqual(newer, {"$literal": document})
        self.assertEqual(existing, "$$ROOT")
        self.assertEqual(kwargs, {"upsert": True, "return_document": ReturnDocument.BEFORE})
        collection.find_one_and_update.return_value = document
        store(chat_record(event))
        collection.find_one_and_update.return_value = {
            name: value for name, value in document.items() if name not in EVENT_METADATA
        }
        store(chat_record(event))
        with self.assertRaisesRegex(InvalidEvent, "^event_seq_conflict$"):
            store(chat_record(event | {"payload": event["payload"] | {"body": "synthetic"}}))
        collection.find_one_and_update.return_value = document
        with self.assertRaisesRegex(InvalidEvent, "^event_seq_conflict$"):
            store(chat_record(event | {"event_id": example("message.updated")["event_id"]}))
        collection.find_one.assert_not_called()

    def test_index_collision_checks_owner_and_retries_concurrent_insert(self):
        collection = Mock()
        store = ChatStore(collection)
        event = example("message.created")
        document = self.parse(event)
        collection.find_one_and_update.side_effect = DuplicateKeyError(
            "synthetic", details={"keyPattern": {"room_id": 1, "seq": 1}}
        )
        collection.find_one.return_value = {"_id": Decimal128("900")}
        with self.assertRaisesRegex(InvalidEvent, "^room_seq_conflict$"):
            store(chat_record(event))
        collection.find_one.assert_called_with(
            {"room_id": document["room_id"], "seq": document["seq"]}, {"_id": 1}
        )
        for owner in ({"_id": document["_id"]}, None):
            with self.subTest(owner=owner), self.assertRaises(AutoReconnect):
                collection.find_one.return_value = owner
                store(chat_record(event))
        collection.find_one_and_update.side_effect = DuplicateKeyError(
            "synthetic", details={"keyPattern": {"_id": 1}}
        )
        with self.assertRaises(AutoReconnect):
            store(chat_record(event))
