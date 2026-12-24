"""새 로컬 Kafka·MongoDB에서 채팅 적재와 세 컨슈머의 공존을 검증한다."""

import json
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Barrier
from uuid import uuid4

from bson import Decimal128, json_util
from confluent_kafka import ConsumerGroupTopicPartitions, Producer, TopicPartition
from isolated_activity import timestamp
from isolated_comments import snapshot
from isolated_stack import IsolatedStack, until
from mongodb import activity, comments
from mongodb.chat import GROUP, ROOM_SEQ_INDEX, TOPIC, ChatStore, chat_collection
from mongodb.consumer import DLQ_TOPIC, InvalidEvent
from pymongo.errors import ConnectionFailure
from test_activity import MAX_ID, example
from test_chat import chat_record

ROOM_ID = MAX_ID - 9


def synthetic(kind, event_seq, *, message_id=MAX_ID, room_seq=MAX_ID - 2, **payload):
    event = example(f"message.{kind}")
    event.update(event_id=str(uuid4()), aggregate_id=message_id, event_seq=event_seq)
    event["payload"].update(
        message_id=message_id,
        room_id=ROOM_ID,
        seq=room_seq,
        sender_id=MAX_ID - 3,
        reply_to_id=MAX_ID - 4,
        **payload,
    )
    return event


class IsolatedChatTest(IsolatedStack):
    component = "chat"
    group = GROUP
    topic = TOPIC
    topic_days = 3

    def setUp(self):
        super().setUp()
        self.collection = chat_collection(self.client)
        self.collection.create_index(list(ROOM_SEQ_INDEX.items()), unique=True)
        self.producer = Producer(self.config | {"partitioner": "murmur2_random", "acks": "all"})
        self.add_topic(DLQ_TOPIC, 1, 14)

    def send(self, event):
        delivered = []
        self.producer.produce(
            TOPIC,
            key=str(event["payload"]["room_id"]).encode("ascii"),
            value=json.dumps(event).encode(),
            headers={"event_type": event["event_type"], "schema_version": "1"},
            on_delivery=lambda error, message: delivered.append((error, message)),
        )
        self.assertEqual(self.producer.flush(10), 0)
        error, message = delivered[0]
        self.assertIsNone(error)
        return message.partition(), message.offset()

    def test_three_consumers_share_kafka_and_mongodb(self):
        self.add_topic(activity.TOPIC, 6, 7)
        self.add_topic(comments.TOPIC, 6, 7)
        activities = activity.activity_collection(self.client)
        comment_docs = comments.comments_collection(self.client)
        activities.create_index("expires_at", expireAfterSeconds=0)
        comment_docs.create_index([("post_id", 1), ("parent_id", 1), ("created_at", 1), ("_id", 1)])

        chat_created = synthetic("created", MAX_ID - 1, body="synthetic-chat")
        chat_deleted = synthetic("deleted", MAX_ID)
        comment_created = snapshot("created", MAX_ID, MAX_ID - 1)
        comment_updated = snapshot("updated", MAX_ID, MAX_ID, content="synthetic-comment")
        now = datetime.now(UTC)
        follow = example("follow.created")
        follow.update(event_id=str(uuid4()), occurred_at=timestamp(now), event_seq=MAX_ID)

        cases = (
            ("chat", GROUP, TOPIC, self.collection, chat_created, chat_deleted, ROOM_ID),
            (
                "comments",
                comments.GROUP,
                comments.TOPIC,
                comment_docs,
                comment_created,
                comment_updated,
                comment_created["payload"]["post_id"],
            ),
            (
                "activity",
                activity.GROUP,
                activity.TOPIC,
                activities,
                follow,
                follow,
                follow["payload"]["follower_id"],
            ),
        )
        workers = [self.start(mode, component=mode) for mode, *_ in cases]
        expected_dlq = []
        for partition, (_, _, topic, _, first, second, number) in enumerate(cases):
            key = str(number).encode("ascii")
            self.assertEqual(self.produce(first, partition, key, topic=topic), 0)
            self.assertEqual(self.produce(second, partition, key, topic=topic), 1)
            invalid = self.produce(second, partition, key, invalid=True, topic=topic)
            self.assertEqual(invalid, 2)
            expected_dlq.append((topic, partition, invalid, "invalid_json"))

        def committed(group):
            results = self.admin.list_consumer_group_offsets(
                [ConsumerGroupTopicPartitions(group)], request_timeout=5
            )
            return {
                (offset.topic, offset.partition): offset.offset
                for offset in results[group].result().topic_partitions
            }

        for partition, (_, group, topic, collection, *_events) in enumerate(cases):
            expected = {(topic, partition): 3}
            until(
                lambda group=group, expected=expected: committed(group) == expected,
                "그룹 커밋 미도달",
            )
            self.assertEqual(collection.count_documents({}), 1)
            print(
                f"{topic} → {group} → {collection.full_name}, 파티션 {partition} 커밋 3, 문서 1건"
            )

        chat_doc = self.collection.find_one({})
        self.assertEqual(chat_doc["message_type"], "deleted")
        self.assertIsNone(chat_doc["body"])
        self.assertIsNone(chat_doc["ref_id"])
        self.assertEqual(chat_doc["seq"], Decimal128(str(MAX_ID - 2)))
        self.assertEqual(chat_doc["reply_to_id"], Decimal128(str(MAX_ID - 4)))
        updated = comment_docs.find_one({})
        self.assertEqual(updated["content"], "synthetic-comment")
        self.assertEqual(updated["event_type"], "comment.updated")
        stored_follow = activities.find_one({})
        self.assertEqual(stored_follow["_id"], follow["event_id"])
        self.assertEqual(stored_follow["event_type"], "follow.created")
        self.assertEqual(
            stored_follow["expires_at"],
            datetime.fromisoformat(follow["occurred_at"]) + timedelta(days=30),
        )
        for doc in (chat_doc, updated, stored_follow):
            self.assertEqual(doc["event_seq"], Decimal128(str(MAX_ID)))

        self.probe.assign([TopicPartition(DLQ_TOPIC, 0, 0)])
        quarantined = []
        for _ in cases:
            record = self.probe.poll(5)
            self.assertIsNotNone(record)
            self.assertIsNone(record.error())
            self.assertIsNone(record.key())
            self.assertIsNone(record.headers())
            payload = json.loads(record.value())
            self.assertEqual(set(payload), {"topic", "partition", "offset", "error_type"})
            quarantined.append(
                tuple(payload[field] for field in ("topic", "partition", "offset", "error_type"))
            )
        self.assertCountEqual(quarantined, expected_dlq)
        self.assertIsNone(self.probe.poll(1))
        for process, logfile in workers:
            self.assertIsNone(process.poll())
            output = logfile.read_text()
            for private in (
                self.uri,
                self.bootstrap,
                str(ROOM_ID),
                "synthetic-chat",
                "synthetic-comment",
            ):
                self.assertNotIn(private, output)
        print("공용 격리 토픽 메타데이터 3건", json.dumps(sorted(quarantined)))

    def test_real_storage_order_conflicts_and_crash_replay(self):
        created = synthetic("created", MAX_ID - 3, body="synthetic-create")
        partition, first = self.send(created)
        gated, gate_log = self.start("crash", crash=True)
        until(
            lambda: "commit-gate" in gate_log.read_text(),
            "저장 후 커밋 직전 지점에 도달하지 못했습니다.",
        )
        key = {"_id": Decimal128(str(MAX_ID))}
        initial = self.collection.find_one(key)
        self.assertEqual(initial["body"], "synthetic-create")
        before_kill = self.offset(partition)
        self.assertLess(before_kill, 0)
        gated.kill()
        gated.wait(timeout=5)
        after_kill = self.offset(partition)
        self.assertLess(after_kill, 0)
        worker, worker_log = self.start("normal")
        until(lambda: self.offset(partition) == first + 1, "재시작 후 커밋 실패", timeout=70)
        self.assertEqual(self.collection.find_one(key), initial)
        print(
            f"파티션 {partition} SIGKILL 전후 브로커 오프셋 {before_kill} → {after_kill}, "
            f"재시작 후 {first + 1}"
        )

        def send_and_commit(event):
            actual_partition, offset = self.send(event)
            self.assertEqual(actual_partition, partition)
            until(lambda: self.offset(partition) == offset + 1, "채팅 레코드 커밋 실패")
            return offset

        updated = synthetic("updated", MAX_ID - 2, body="$$ROOT")
        updated_offset = send_and_commit(updated)
        self.assertEqual(self.collection.find_one(key)["body"], "$$ROOT")
        deleted = synthetic("deleted", MAX_ID - 1)
        deleted_offset = send_and_commit(deleted)
        tombstone = self.collection.find_one(key)
        for name, value in (
            ("_id", MAX_ID),
            ("room_id", ROOM_ID),
            ("seq", MAX_ID - 2),
            ("sender_id", MAX_ID - 3),
            ("reply_to_id", MAX_ID - 4),
            ("event_seq", MAX_ID - 1),
        ):
            self.assertEqual(tombstone[name], Decimal128(str(value)))
        self.assertEqual(tombstone["message_type"], "deleted")
        self.assertIsNone(tombstone["body"])
        self.assertIsNone(tombstone["ref_id"])
        self.assertEqual(tombstone["created_at"], initial["created_at"])

        stale_offset = send_and_commit(updated)
        replay_offset = send_and_commit(deleted)
        collision = synthetic("created", MAX_ID, message_id=MAX_ID - 20, body="synthetic-collision")
        collision_offset = send_and_commit(collision)
        conflict = deleted | {"payload": deleted["payload"] | {"reply_to_id": MAX_ID - 5}}
        conflict_offset = send_and_commit(conflict)
        self.assertEqual(self.collection.find_one(key), tombstone)
        self.assertEqual(self.collection.count_documents({}), 1)
        captured = synthetic(
            "captured",
            MAX_ID,
            message_id=MAX_ID - 20,
            room_seq=MAX_ID - 10,
            message_type="image",
            body="synthetic-capture",
            ref_id=MAX_ID - 6,
        )
        captured_offset = send_and_commit(captured)
        capture_doc = self.collection.find_one({"_id": Decimal128(str(MAX_ID - 20))})
        self.assertEqual(capture_doc["body"], "synthetic-capture")
        self.assertEqual(capture_doc["ref_id"], Decimal128(str(MAX_ID - 6)))
        self.assertEqual(capture_doc["event_seq"], Decimal128(str(MAX_ID)))
        self.assertEqual(self.collection.count_documents({}), 2)

        self.probe.assign([TopicPartition(DLQ_TOPIC, 0, 0)])
        dlq = []
        for _ in range(2):
            record = self.probe.poll(5)
            self.assertIsNotNone(record)
            self.assertIsNone(record.error())
            self.assertIsNone(record.key())
            self.assertIsNone(record.headers())
            dlq.append(json.loads(record.value()))
        self.assertIsNone(self.probe.poll(1))
        self.assertEqual(
            dlq,
            [
                {
                    "topic": TOPIC,
                    "partition": partition,
                    "offset": collision_offset,
                    "error_type": "room_seq_conflict",
                },
                {
                    "topic": TOPIC,
                    "partition": partition,
                    "offset": conflict_offset,
                    "error_type": "event_seq_conflict",
                },
            ],
        )
        self.assertIsNone(worker.poll())
        for private in (self.uri, self.bootstrap, str(ROOM_ID), "synthetic-collision", "$$ROOT"):
            self.assertNotIn(private, worker_log.read_text())
        print(
            "브로커 커밋 위치",
            {
                "create": first + 1,
                "update": updated_offset + 1,
                "delete": deleted_offset + 1,
                "stale": stale_offset + 1,
                "replay": replay_offset + 1,
                "room_conflict": collision_offset + 1,
                "event_conflict": conflict_offset + 1,
                "capture": captured_offset + 1,
            },
        )
        print("실제 브로커 DLQ", json.dumps(dlq))
        for document in (tombstone, capture_doc):
            evidence = {
                key: value
                for key, value in document.items()
                if key not in {"body", "event_id", "room_id"}
            }
            if document["body"] is None:
                evidence["body"] = None
            print(
                "실제 BSON",
                json_util.dumps(evidence, json_options=json_util.CANONICAL_JSON_OPTIONS),
            )

    def test_concurrent_creation_and_updates(self):
        store = ChatStore(self.collection)

        def race(events):
            barrier = Barrier(len(events))

            def insert(event):
                message = chat_record(event)
                barrier.wait(timeout=5)
                return until(lambda: retry(message), "동시 삽입 재확인 실패", timeout=5)

            def retry(message):
                try:
                    store(message)
                    return True
                except InvalidEvent as exc:
                    return str(exc)
                except ConnectionFailure:
                    return None

            with ThreadPoolExecutor(max_workers=len(events)) as pool:
                return list(pool.map(insert, events))

        initial = synthetic("created", MAX_ID - 3, body="synthetic-initial")
        self.assertEqual(race([initial] * 6), [True] * 6)
        key = {"_id": Decimal128(str(MAX_ID))}
        self.assertEqual(self.collection.count_documents({}), 1)
        left = synthetic("updated", MAX_ID - 2, body="synthetic-left")
        right = synthetic("updated", MAX_ID - 2, body="synthetic-right")
        self.assertCountEqual(race([left, right]), [True, "event_seq_conflict"])
        winner = self.collection.find_one(key)
        self.assertIn(winner["event_id"], {left["event_id"], right["event_id"]})
        self.assertEqual(race([initial, synthetic("deleted", MAX_ID - 1)]), [True, True])
        self.assertEqual(self.collection.find_one(key)["message_type"], "deleted")
        first = synthetic("captured", MAX_ID, message_id=MAX_ID - 20, room_seq=20)
        second = synthetic("captured", MAX_ID, message_id=MAX_ID - 21, room_seq=20)
        self.assertCountEqual(race([first, second]), [True, "room_seq_conflict"])
        self.assertEqual(self.collection.count_documents({}), 2)
        print(
            "MongoDB 동시 쓰기 재전송 6개에서 문서 1건, "
            "동일 순번과 방 순번 충돌 각 1건, 최신 삭제 유지"
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
