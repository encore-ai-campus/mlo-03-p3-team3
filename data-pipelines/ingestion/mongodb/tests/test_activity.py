import json
import unittest
from datetime import UTC, datetime
from decimal import Decimal
from unittest.mock import Mock

from bson import BSON
from mongodb.activity import (
    GROUP,
    TOPIC,
    ActivityStore,
    activity_document,
    load_contracts,
)
from mongodb.consumer import DLQ_TOPIC, InvalidEvent, consumer_client, process_batch, run
from mongodb.event_wire import CONTRACTS
from pymongo.errors import AutoReconnect, DuplicateKeyError

MAX_ID = 2**64 - 1


def example(event_type):
    return json.loads(
        (CONTRACTS / "examples" / f"{event_type}.v1.json").read_text(encoding="utf-8")
    )


def record(event, *, key=..., partition=0, offset=0):
    payload = event["payload"]
    if key is ...:
        actor = payload.get("user_id", payload.get("follower_id"))
        key = None if actor is None else str(actor).encode()
    message = Mock()
    message.value.return_value = json.dumps(event).encode()
    message.key.return_value = key
    message.headers.return_value = None
    message.topic.return_value = TOPIC
    message.partition.return_value = partition
    message.offset.return_value = offset
    message.error.return_value = None
    return message


class ActivityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.contracts = load_contracts()

    def parse(self, event, **kwargs):
        return activity_document(record(event, **kwargs), self.contracts)

    def test_every_activity_contract_example(self):
        self.assertEqual(len(self.contracts), 18)
        for event_type in self.contracts:
            with self.subTest(event_type=event_type):
                document = self.parse(example(event_type))
                BSON.encode(document)
                self.assertEqual(document["event_type"], event_type)
                self.assertNotIn("user_id", document["payload"])

    def test_follow_uint64_ids_and_outbox_expiry(self):
        event = example("follow.created")
        event["event_seq"] = event["aggregate_id"] = MAX_ID
        event["payload"] = {"follower_id": MAX_ID - 1, "followee_id": MAX_ID}
        event["occurred_at"] = "2026-12-23T04:00:01.123Z"
        document = self.parse(event)
        self.assertEqual(document["user_id"].to_decimal(), Decimal(MAX_ID - 1))
        self.assertEqual(document["aggregate_id"].to_decimal(), Decimal(MAX_ID))
        self.assertEqual(document["payload"]["followee_id"].to_decimal(), Decimal(MAX_ID))
        self.assertEqual(document["event_seq"].to_decimal(), Decimal(MAX_ID))
        self.assertEqual(document["expires_at"], datetime(2027, 1, 22, 4, 0, 1, 123000, tzinfo=UTC))
        self.assertNotIn("received_at", document)
        with self.assertRaisesRegex(InvalidEvent, "^invalid_key$"):
            self.parse(event, key=str(MAX_ID).encode())

    def test_guest_and_received_at_expiry(self):
        event = example("search.completed")
        event["payload"]["user_id"] = None
        event["received_at"] = "2026-12-23T04:01:01.123Z"
        event["payload"]["unrecognized_field"] = "synthetic"
        document = self.parse(event)
        self.assertIsNone(document["user_id"])
        self.assertEqual(document["expires_at"], datetime(2027, 1, 22, 4, 1, 1, 123000, tzinfo=UTC))
        self.assertNotIn("unrecognized_field", document["payload"])
        with self.assertRaisesRegex(InvalidEvent, "^invalid_key$"):
            self.parse(event, key=b"")

    def test_invalid_wire_types_and_schema_version(self):
        event = example("like.added")
        for version in (True, 1.0, 2, "1", None):
            with (
                self.subTest(version=version),
                self.assertRaisesRegex(InvalidEvent, "^unsupported_schema_version$"),
            ):
                self.parse(event | {"schema_version": version})
        with self.assertRaisesRegex(InvalidEvent, "^invalid_contract$"):
            self.parse(event | {"payload": event["payload"] | {"post_id": float(MAX_ID)}})
        with self.assertRaisesRegex(InvalidEvent, "^invalid_id_range$"):
            self.parse(event | {"aggregate_id": MAX_ID + 1})
        with self.assertRaisesRegex(InvalidEvent, "^invalid_date$"):
            self.parse(event | {"occurred_at": "2026-02-31T04:00:01.123Z"})

    def test_invalid_json_and_conflicting_header(self):
        message = record(example("post.exposed"))
        message.headers.return_value = [("schema_version", b"2")]
        with self.assertRaisesRegex(InvalidEvent, "^invalid_headers$"):
            activity_document(message, self.contracts)
        for value in (None, b"\xff", b'{"a":1,"a":2}', b'{"a":NaN}', b'{"a":1e999}'):
            with self.subTest(value=value), self.assertRaisesRegex(InvalidEvent, "^invalid_json$"):
                message.value.return_value = value
                activity_document(message, self.contracts)

    def test_search_click_keeps_link_and_uses_the_click_as_its_own_key(self):
        start, change, click = [
            self.parse(example(name))
            for name in ("search.completed", "search.refined", "search.result_clicked")
        ]
        self.assertEqual(len({row["_id"] for row in (start, change, click)}), 3)
        self.assertEqual(len({row["payload"]["search_id"] for row in (start, change, click)}), 1)
        self.assertEqual(click["payload"]["object_id"], click["aggregate_id"])
        self.assertEqual(click["payload"]["rank"], 3)
        with self.assertRaisesRegex(InvalidEvent, "^invalid_contract$"):
            self.parse(example("search.completed") | {"event_type": "search.result_clicked"})

    def test_served_keeps_only_anonymous_search_results(self):
        event = example("search.served")
        page = self.parse(event)
        self.assertIsNone(page["user_id"])
        self.assertEqual([i.to_decimal() for i in page["payload"]["post_ids"]], [50605, 50602])
        self.assertEqual(page["payload"]["first_position"], 3)
        with self.assertRaisesRegex(InvalidEvent, "^invalid_contract$"):
            self.parse(event | {"payload": event["payload"] | {"user_id": 7}})

    def test_served_replay_keeps_the_order_and_conditions(self):
        collection = Mock()
        store = ActivityStore(collection)
        event = example("search.served") | {"received_at": "2099-01-01T00:00:00.000Z"}
        collection.insert_one.side_effect = DuplicateKeyError(
            "synthetic", details={"keyPattern": {"_id": 1}}
        )
        collection.find_one.return_value = self.parse(event)
        store(record(event))
        for change in ({"sort": "latest"}, {"first_position": 1}, {"post_ids": [50602, 50605]}):
            with self.subTest(change=change), self.assertRaisesRegex(InvalidEvent, "^event_id_conflict$"):
                store(record(event | {"payload": event["payload"] | change}))

    def test_event_without_an_activity_contract_is_ignored(self):
        self.assertIsNone(
            self.parse(example("search.completed") | {"event_type": "search.unknown"})
        )
        self.assertIsNone(
            self.parse(example("search.completed") | {"event_type": "comment.created"})
        )

    def test_duplicate_preserves_first_document_and_conflict_is_rejected(self):
        collection = Mock()
        store = ActivityStore(collection)
        event = example("search.completed")
        event["occurred_at"] = event["received_at"] = (
            datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")
        )
        original = self.parse(event)
        collection.insert_one.side_effect = DuplicateKeyError(
            "synthetic", details={"keyPattern": {"_id": 1}}
        )
        collection.find_one.return_value = original
        store(record(event | {"received_at": "2099-01-01T00:00:00.000Z"}))
        collection.update_one.assert_not_called()

        for changed in (
            event | {"payload": event["payload"] | {"user_id": 73}},
            event | {"payload": event["payload"] | {"keyword_id": 73}},
            example("ad.served")
            | {"event_id": event["event_id"], "received_at": event["received_at"]},
        ):
            with self.assertRaisesRegex(InvalidEvent, "^event_id_conflict$"):
                store(record(changed))
        collection.find_one.return_value = None
        with self.assertRaises(AutoReconnect):
            store(record(event))

    def test_expired_record_never_writes(self):
        event = example("like.added") | {"occurred_at": "2001-01-01T00:00:00.000Z"}
        collection = Mock()
        ActivityStore(collection)(record(event))
        collection.insert_one.assert_not_called()


class ConsumerTests(unittest.TestCase):
    def setUp(self):
        self.consumer = Mock()
        self.consumer.commit.return_value = []
        self.producer = Mock()
        self.producer.flush.return_value = 0
        self.message = record(example("like.added"), offset=9)

    def test_no_kafka_automatic_commit_or_store_on_close(self):
        with unittest.mock.patch("mongodb.consumer.Consumer") as client:
            consumer_client({}, GROUP)
        config = client.call_args.args[0]
        self.assertIs(config["enable.auto.commit"], False)
        self.assertIs(config["enable.auto.offset.store"], False)

    def test_run_waits_five_seconds_and_commits_before_the_next_read(self):
        steps, stopping = Mock(), Mock(side_effect=[False] * 3 + [True])
        steps.consume.side_effect = [[self.message]]
        steps.commit.return_value = []
        run(steps, self.producer, TOPIC, steps.save, stopping)
        steps.consume.assert_called_once_with(num_messages=200, timeout=5)
        self.assertEqual(
            [call[0] for call in steps.method_calls],
            ["subscribe", "consume", "save", "commit", "close"],
        )

    def test_records_read_while_stopping_are_left_for_the_next_start(self):
        stopped = []
        self.consumer.consume.side_effect = lambda **_: stopped.append(1) or [self.message]
        handler = Mock()
        run(self.consumer, self.producer, TOPIC, handler, lambda: bool(stopped))
        handler.assert_not_called()
        self.consumer.commit.assert_not_called()
        self.consumer.close.assert_called_once_with()

    def test_failed_partition_rewinds_without_blocking_other_partition(self):
        good = record(example("like.added"), offset=5)
        after = record(example("like.added"), offset=10)
        other = record(example("like.added"), partition=1, offset=2)
        handler = Mock(side_effect=[None, AutoReconnect(), None])
        retrying = process_batch(
            self.consumer, self.producer, [good, self.message, after, other], handler, lambda: False
        )
        self.assertTrue(retrying)
        self.assertEqual(
            [call.args[0] for call in handler.call_args_list], [good, self.message, other]
        )
        offsets = self.consumer.commit.call_args.kwargs["offsets"]
        self.assertEqual([(item.partition, item.offset) for item in offsets], [(0, 6), (1, 3)])
        self.assertIs(self.consumer.commit.call_args.kwargs["asynchronous"], False)
        self.assertEqual(self.consumer.seek.call_args.args[0].offset, 9)

    def test_format_retries_and_metadata_only_after_ack(self):
        handler = Mock(side_effect=InvalidEvent("invalid_contract"))
        self.producer.produce.side_effect = lambda *args, **kwargs: kwargs["on_delivery"](
            None, None
        )
        process_batch(self.consumer, self.producer, [self.message], handler, lambda: False)
        self.assertEqual(handler.call_count, 3)
        sent = self.producer.produce.call_args
        self.assertEqual(sent.args, (DLQ_TOPIC,))
        self.assertNotIn("key", sent.kwargs)
        self.assertEqual(
            json.loads(sent.kwargs["value"]),
            {"topic": TOPIC, "partition": 0, "offset": 9, "error_type": "invalid_contract"},
        )
        self.assertEqual(self.consumer.commit.call_args.kwargs["offsets"][0].offset, 10)

    def test_dlq_failure_never_commits_or_processes_following_offset(self):
        handler = Mock(side_effect=InvalidEvent("invalid_contract"))
        self.producer.produce.side_effect = lambda *args, **kwargs: kwargs["on_delivery"](
            object(), None
        )
        later = record(example("like.added"), offset=10)
        with self.assertRaises(RuntimeError):
            process_batch(
                self.consumer, self.producer, [self.message, later], handler, lambda: False
            )
        self.assertEqual([call.args[0] for call in handler.call_args_list], [self.message] * 3)
        self.consumer.commit.assert_not_called()
