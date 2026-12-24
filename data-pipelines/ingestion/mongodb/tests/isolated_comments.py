"""새 로컬 컨테이너에서만 실행하는 Kafka·MongoDB 댓글 적재 시험."""

import json
import signal
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from threading import Barrier
from uuid import uuid4

from bson.decimal128 import Decimal128
from confluent_kafka import TopicPartition
from isolated_stack import IsolatedStack, docker, until
from mongodb.comments import GROUP, TOPIC, CommentStore, comments_collection
from mongodb.consumer import DLQ_TOPIC, InvalidEvent
from pymongo.errors import DuplicateKeyError
from test_comments import MAX_ID, example, record


def snapshot(kind, comment_id, seq, *, post_id=MAX_ID, **payload):
    event = example(f"comment.{kind}")
    event.update(event_id=str(uuid4()), aggregate_id=comment_id, event_seq=seq)
    event["payload"].update(comment_id=comment_id, post_id=post_id, parent_id=None)
    event["payload"].update(payload)
    return event


class IsolatedCommentsTest(IsolatedStack):
    component = "comments"
    group = GROUP
    topic = TOPIC

    def setUp(self):
        super().setUp()
        self.collection = comments_collection(self.client)
        self.collection.create_index(
            [("post_id", 1), ("parent_id", 1), ("created_at", 1), ("_id", 1)]
        )
        self.add_topic(DLQ_TOPIC, 1, 14)

    def send(self, event, partition=0):
        return self.produce(event, partition, str(event["payload"]["post_id"]).encode())

    def deliver(self, event, partition=0):
        offset = self.send(event, partition)
        until(lambda: self.offset(partition) == offset + 1, "Kafka 커밋 확인 실패")
        return offset + 1

    def document(self, comment_id):
        return self.collection.find_one({"_id": Decimal128(str(comment_id))})

    def expect_document(self, event):
        doc = self.document(event["aggregate_id"])
        payload = event["payload"]
        self.assertEqual(
            doc,
            {
                "_id": Decimal128(str(event["aggregate_id"])),
                "post_id": Decimal128(str(payload["post_id"])),
                "parent_id": None
                if payload["parent_id"] is None
                else Decimal128(str(payload["parent_id"])),
                "author_id": Decimal128(str(payload["author_id"])),
                "status": payload["status"],
                "content": payload["content"],
                "version": payload["version"],
                "event_seq": Decimal128(str(event["event_seq"])),
                "created_at": datetime.fromisoformat(payload["created_at"]),
                "updated_at": datetime.fromisoformat(payload["updated_at"]),
                "event_id": event["event_id"],
                "event_type": event["event_type"],
                "occurred_at": datetime.fromisoformat(event["occurred_at"]),
            },
        )
        self.assertIs(doc["updated_at"].tzinfo, UTC)
        return doc

    def test_kafka_lifecycle_crash_mongo_outage_and_concurrency(self):
        root = MAX_ID - 1
        created = snapshot("created", root, 37, author_id=MAX_ID - 2)
        first = self.send(created)
        stuck, gate_log = self.start("crash", crash=True)
        until(lambda: "commit-gate" in gate_log.read_text(), "커밋 직전 중단 지점 미도달")
        self.expect_document(created)
        before = self.offset(0)
        self.assertLess(before, 0)
        stuck.kill()
        self.assertEqual(stuck.wait(timeout=5), -signal.SIGKILL)
        after = self.offset(0)
        self.assertEqual(after, before)
        worker, worker_log = self.start("normal")
        until(lambda: self.offset(0) == first + 1, "재처리 후 커밋 실패", timeout=70)
        replay_offset = self.deliver(created)
        self.expect_document(created)
        self.assertEqual(self.collection.count_documents({"_id": Decimal128(str(root))}), 1)
        print(
            f"파티션 0 생성 순번 37 문서 1건, SIGKILL 전후 커밋 {before}/{after}, "
            f"재처리 {first + 1}, 재전송 {replay_offset}"
        )

        updated = snapshot("updated", root, 38, author_id=MAX_ID - 2, content="$status")
        hidden = snapshot("hidden", root, 39, author_id=MAX_ID - 2)
        old_restore = snapshot("restored", root, 38, author_id=MAX_ID - 2)
        restored = snapshot("restored", root, 40, author_id=MAX_ID - 2, content="$$ROOT")
        deleted = snapshot("deleted", root, 42, author_id=MAX_ID - 2)
        delayed = snapshot("updated", root, 41, author_id=MAX_ID - 2)
        delayed["occurred_at"] = "2026-12-23T03:05:07.123Z"
        observations = []
        for sent, expected in (
            (updated, updated),
            (hidden, hidden),
            (old_restore, hidden),
            (restored, restored),
            (deleted, deleted),
            (delayed, deleted),
        ):
            offset = self.deliver(sent)
            document = self.expect_document(expected)
            observations.append(
                (
                    offset,
                    sent["event_seq"],
                    str(document["event_seq"]),
                    document["status"],
                    document["content"],
                )
            )
        print(f"파티션 0 (커밋, 입력 순번, 저장 순번, 상태, 합성 본문) {observations}")

        marker = "synthetic-private-comment-marker"
        conflict = snapshot("restored", root, 42, author_id=MAX_ID - 2, content=marker)
        conflict_offset = self.deliver(conflict) - 1
        self.expect_document(deleted)
        relation = {"parent_id": root, "author_id": MAX_ID - 2}
        captured = snapshot("captured", MAX_ID, MAX_ID - 2, **relation)
        captured_offset = self.deliver(captured)
        self.expect_document(captured)
        hidden_reply = snapshot("hidden", MAX_ID, MAX_ID - 1, **relation)
        hidden_reply_offset = self.deliver(hidden_reply)
        self.expect_document(hidden_reply)
        deleted_reply = snapshot("deleted", MAX_ID, MAX_ID, **relation)
        deleted_reply_offset = self.deliver(deleted_reply)
        reply_doc = self.expect_document(deleted_reply)
        self.assertEqual(self.collection.count_documents({}), 2)
        print(
            f"파티션 0 동일 순번 충돌 레코드 위치 {conflict_offset}, "
            "대댓글 captured·숨김·삭제 뒤 커밋 "
            f"{captured_offset}/{hidden_reply_offset}/{deleted_reply_offset}, "
            f"댓글·대댓글 2건, 대댓글 순번 {reply_doc['event_seq']}, "
            f"부모 {reply_doc['parent_id']}, 게시글 {reply_doc['post_id']}, "
            f"상태 {reply_doc['status']}, 본문 {reply_doc['content']}, "
            f"수정 시각 {reply_doc['updated_at'].isoformat(timespec='milliseconds')}"
        )

        baseline = snapshot("created", 101, 51, post_id=201)
        failure = snapshot("updated", 101, 52, post_id=201, content="복구 대상")
        tail = snapshot("created", 102, 53, post_id=201, parent_id=101)
        baseline_offset = self.deliver(baseline, 1)
        docker("pause", self.mongo_name)
        try:
            failed = self.send(failure, 1)
            following = self.send(tail, 1)
            warning = f"파티션=1 오프셋={failed}"
            until(
                lambda: worker_log.read_text().count(warning) >= 2,
                "MongoDB 재시도 2회 미관측",
            )
            self.assertEqual(self.offset(1), failed)
            self.assertEqual(failed, baseline_offset)
            print(
                f"파티션 1 MongoDB 중단 시 실패 레코드 위치 {failed}, 후속 위치 {following}, "
                f"두 번 이상 재시도 후 커밋 {self.offset(1)}"
            )
        finally:
            docker("unpause", self.mongo_name)
        until(lambda: self.offset(1) == following + 1, "MongoDB 복구 후 커밋 실패")
        self.expect_document(failure)
        self.expect_document(tail)
        print(f"파티션 1 복구 후 커밋 {following + 1}, 문서 순번 52와 53 확인")

        self.probe.assign([TopicPartition(DLQ_TOPIC, 0, 0)])
        quarantined = self.probe.poll(5)
        self.assertIsNotNone(quarantined)
        self.assertIsNone(quarantined.error())
        self.assertIsNone(quarantined.key())
        self.assertIsNone(quarantined.headers())
        self.assertEqual(
            json.loads(quarantined.value()),
            {
                "topic": TOPIC,
                "partition": 0,
                "offset": conflict_offset,
                "error_type": "event_seq_conflict",
            },
        )
        self.assertIsNone(self.probe.poll(1))
        self.assertNotIn(marker, worker_log.read_text())
        self.assertNotIn(str(root), worker_log.read_text())
        self.assertNotIn(conflict["event_id"], worker_log.read_text())
        self.assertIsNone(worker.poll())
        print(
            "DLQ 1건에서 고정 오류 코드와 출처 3개 필드만 확인, "
            "컨슈머 로그에서 합성 본문·댓글 ID·이벤트 UUID 없음"
        )

        self.concurrent_writes()
        self.duplicate_key_recovery()

    def concurrent_writes(self):
        store = CommentStore(self.collection)
        events = [snapshot("updated", 301, seq, content="$event_seq") for seq in range(60, 76)]
        barrier = Barrier(len(events), timeout=10)

        def write(event):
            barrier.wait()
            store(record(event))

        with ThreadPoolExecutor(max_workers=len(events)) as pool:
            list(pool.map(write, events))
        self.expect_document(events[-1])
        self.assertEqual(self.collection.count_documents({"_id": Decimal128("301")}), 1)

        rivals = [snapshot("updated", 302, 80, content=body) for body in ("$status", "$$ROOT")]
        barrier = Barrier(len(rivals), timeout=10)

        def compete(event):
            try:
                write(event)
            except InvalidEvent as exc:
                return str(exc)
            return "applied"

        with ThreadPoolExecutor(max_workers=len(rivals)) as pool:
            results = list(pool.map(compete, rivals))
        self.assertCountEqual(results, ["applied", "event_seq_conflict"])
        winner = rivals[results.index("applied")]
        self.expect_document(winner)
        store(record(winner))
        self.expect_document(winner)
        print(
            "동일 신규 _id에 순번 60~75 동시 쓰기 16건 후 문서 1건·순번 75, "
            "동일 순번 80 동시 쓰기는 반영 1건·충돌 1건"
        )

    def duplicate_key_recovery(self):
        first = snapshot("created", 303, 90)
        later = snapshot("updated", 303, 91)
        collection = self.collection
        duplicate_codes = []

        class ConditionalInsert:
            def find_one_and_update(self, selector, update, **options):
                if options.get("upsert"):
                    # 첫 삽입이 경쟁에서 뒤처져 기존 문서를 매칭하지 못하는 경로를 재현한다.
                    CommentStore(collection)(record(first))
                    try:
                        return collection.find_one_and_update(
                            selector | {"event_seq": {"$exists": False}},
                            update,
                            **options,
                        )
                    except DuplicateKeyError as exc:
                        duplicate_codes.append(exc.code)
                        raise
                return collection.find_one_and_update(selector, update, **options)

        CommentStore(ConditionalInsert())(record(later))
        self.assertEqual(duplicate_codes, [11000])
        self.expect_document(later)
        print("MongoDB 조건부 삽입 경쟁 재현에서 E11000 1건, 원자 재비교 후 순번 90에서 91로 갱신")


if __name__ == "__main__":
    unittest.main(verbosity=2)
