import json
import unittest
from datetime import UTC, datetime
from unittest.mock import Mock

from bson import BSON
from bson.codec_options import CodecOptions
from bson.decimal128 import Decimal128
from mongodb.comments import EVENT_STATUS, CommentStore, comment_document
from mongodb.consumer import InvalidEvent
from mongodb.event_wire import CONTRACTS, load_contracts
from pymongo.errors import AutoReconnect, DuplicateKeyError

MAX_ID = 2**64 - 1


def example(event_type):
    return json.loads(
        (CONTRACTS / "examples" / f"{event_type}.v2.json").read_text(encoding="utf-8")
    )


def record(event, *, key=..., headers=None):
    message = Mock()
    message.value.return_value = json.dumps(event).encode()
    message.key.return_value = str(event["payload"]["post_id"]).encode() if key is ... else key
    message.headers.return_value = headers
    return message


class CommentTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.contracts = load_contracts(EVENT_STATUS, 2)

    def parse(self, event, **kwargs):
        return comment_document(record(event, **kwargs), self.contracts)

    def test_contract_examples(self):
        self.assertEqual(len(self.contracts), 6)
        for kind in self.contracts:
            with self.subTest(kind=kind):
                event = example(kind)
                doc = self.parse(event)
                self.assertEqual(doc["status"], event["payload"]["status"])
                self.assertEqual(doc["content"], event["payload"]["content"])
                self.assertEqual(doc["event_id"], event["event_id"])
                self.assertEqual(doc["event_type"], kind)
                parent_id = event["payload"]["parent_id"]
                self.assertEqual(
                    doc["parent_id"],
                    None if parent_id is None else Decimal128(str(parent_id)),
                )

    def test_uint64_and_bson_utc_dates(self):
        event = example("comment.captured")
        event.update(aggregate_id=MAX_ID, event_seq=MAX_ID)
        event["payload"].update(
            comment_id=MAX_ID, author_id=0, post_id=MAX_ID - 1, parent_id=MAX_ID - 2
        )
        doc = self.parse(event)
        self.assertEqual(doc, BSON.encode(doc).decode(CodecOptions(tz_aware=True, tzinfo=UTC)))
        self.assertEqual(doc["_id"], Decimal128(str(MAX_ID)))
        self.assertEqual(doc["event_seq"], Decimal128(str(MAX_ID)))
        self.assertEqual(doc["post_id"], Decimal128(str(MAX_ID - 1)))
        self.assertEqual(doc["parent_id"], Decimal128(str(MAX_ID - 2)))
        self.assertEqual(doc["author_id"], Decimal128("0"))
        self.assertEqual(doc["created_at"], datetime(2026, 12, 23, 1, 29, 26, 636000, tzinfo=UTC))

    def test_invalid_envelope_and_wire_fields(self):
        event = example("comment.updated")
        for update, reason in (
            ({"schema_version": True}, "unsupported_schema_version"),
            ({"schema_version": 2.0}, "unsupported_schema_version"),
            ({"schema_version": 1}, "unsupported_schema_version"),
            ({"aggregate_id": event["aggregate_id"] + 1}, "invalid_aggregate_id"),
            ({"event_id": "invalid"}, "invalid_contract"),
            ({"event_seq": -1}, "invalid_id_range"),
            ({"event_seq": MAX_ID + 1}, "invalid_id_range"),
            ({"event_seq": 42.0}, "invalid_contract"),
            ({"occurred_at": "2026-02-30T02:05:07.123Z"}, "invalid_date"),
        ):
            with (
                self.subTest(update=update),
                self.assertRaisesRegex(InvalidEvent, f"^{reason}$"),
            ):
                self.parse(event | update)
        with self.assertRaisesRegex(InvalidEvent, "^invalid_key$"):
            self.parse(event, key=b"050605")
        with self.assertRaisesRegex(InvalidEvent, "^invalid_headers$"):
            self.parse(event, headers=[("event_type", b"comment.updated")] * 2)

    def test_invalid_payload_is_rejected_without_details(self):
        event = example("comment.hidden")
        for update, reason in (
            ({"content": "합성 비공개 본문"}, "invalid_content"),
            ({"status": "active"}, "invalid_status"),
            ({"parent_id": event["aggregate_id"]}, "invalid_parent_id"),
            ({"parent_id": -1}, "invalid_id_range"),
            ({"parent_id": True}, "invalid_contract"),
            ({"version": 2**31}, "invalid_comment_version"),
            ({"updated_at": "2026-12-23T02:05:07.123+00:00"}, "invalid_date"),
        ):
            with (
                self.subTest(update=update),
                self.assertRaisesRegex(InvalidEvent, f"^{reason}$"),
            ):
                self.parse(event | {"payload": event["payload"] | update})
        active = example("comment.updated")
        for content in (None, "\ud800", "가" * 501):
            with self.assertRaisesRegex(InvalidEvent, "^invalid_content$"):
                self.parse(active | {"payload": active["payload"] | {"content": content}})

    def test_unknown_fields_and_event_types(self):
        event = example("comment.captured")
        self.assertEqual(
            self.parse(event | {"payload": event["payload"] | {"extra": "test"}, "extra": 1}),
            self.parse(event),
        )
        self.assertIsNone(self.parse(event | {"event_type": "comment.future"}))
        for status in ("hidden", "deleted"):
            self.assertIsNone(
                self.parse(
                    event | {"payload": event["payload"] | {"status": status, "content": None}}
                )["content"]
            )

    def test_upsert_uses_id_filter_and_literal_replacement(self):
        event = example("comment.created")
        event["payload"]["content"] = "$$ROOT"
        collection = Mock()
        collection.find_one_and_update.return_value = None
        CommentStore(collection)(record(event))
        call = collection.find_one_and_update.call_args
        self.assertEqual(call.args[0], {"_id": self.parse(event)["_id"]})
        self.assertEqual(
            call.args[1][0]["$replaceWith"]["$cond"][1], {"$literal": self.parse(event)}
        )
        self.assertTrue(call.kwargs["upsert"])

    def test_competing_insert_rechecks_atomically_and_classifies_same_sequence(self):
        event = example("comment.updated")
        doc = self.parse(event)
        collection = Mock()
        store = CommentStore(collection)
        collision = DuplicateKeyError("synthetic", details={"keyPattern": {"_id": 1}})
        for current in (
            doc,
            doc | {"event_seq": Decimal128(str(event["event_seq"] + 1))},
        ):
            collection.find_one_and_update.side_effect = [collision, current]
            store(record(event))
            self.assertFalse(collection.find_one_and_update.call_args.kwargs.get("upsert", False))
        for change in ({"content": "충돌"}, {"event_id": "다른 합성 이벤트"}):
            collection.find_one_and_update.side_effect = [collision, doc | change]
            with self.assertRaisesRegex(InvalidEvent, "^event_seq_conflict$"):
                store(record(event))
        collection.find_one_and_update.side_effect = [collision, None]
        with self.assertRaises(AutoReconnect):
            store(record(event))
        collection.find_one_and_update.side_effect = DuplicateKeyError(
            "synthetic", details={"keyPattern": {"other": 1}}
        )
        with self.assertRaises(DuplicateKeyError):
            store(record(event))
