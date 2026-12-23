"""새 로컬 컨테이너에서만 실행하는 Kafka·MongoDB 적재 시험."""

import json
import os
import socket
import subprocess
import sys
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from time import monotonic, sleep
from uuid import uuid4

from confluent_kafka import Consumer, Producer, TopicPartition
from confluent_kafka.admin import AdminClient, NewTopic
from mongodb.activity import GROUP, TOPIC, activity_collection
from mongodb.consumer import DLQ_TOPIC
from pymongo import MongoClient
from pymongo.errors import ConnectionFailure
from test_activity import MAX_ID, example

CRASH_GATE = """
import signal
from mongodb import activity

make_consumer = activity.consumer_client

class CommitGate:
    def __init__(self, *args):
        self.client = make_consumer(*args)

    def __getattr__(self, name):
        return getattr(self.client, name)

    def commit(self, **kwargs):
        print("commit-gate", flush=True)
        signal.pause()

activity.consumer_client = CommitGate
raise SystemExit(activity.main())
"""


def docker(*args):
    return subprocess.check_output(["docker", *args], text=True, timeout=30).strip()


def timestamp(moment):
    return moment.isoformat(timespec="milliseconds").replace("+00:00", "Z")


def until(predicate, description, timeout=30):
    deadline = monotonic() + timeout
    while monotonic() < deadline:
        result = predicate()
        if result:
            return result
        sleep(0.2)
    raise AssertionError(description)


def stop(process):
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)


class IsolatedActivityTest(unittest.TestCase):
    def setUp(self):
        endpoint = os.environ.get("DOCKER_HOST")
        if os.environ.get("DOCKER_CONTEXT") or not endpoint:
            endpoint = docker("context", "inspect", "--format", "{{.Endpoints.docker.Host}}")
        self.assertTrue(endpoint.startswith("unix://"), "로컬 Docker 소켓이 필요합니다.")
        run_id = uuid4().hex[:10]
        kafka_name = f"tmi-activity-test-kafka-{run_id}"
        self.mongo_name = f"tmi-activity-test-mongo-{run_id}"
        with socket.socket() as port_probe:
            port_probe.bind(("127.0.0.1", 0))
            self.bootstrap = f"127.0.0.1:{port_probe.getsockname()[1]}"
        kafka_env = {
            "NODE_ID": "1",
            "PROCESS_ROLES": "broker,controller",
            "LISTENERS": "PLAINTEXT://:19092,CONTROLLER://:19093",
            "ADVERTISED_LISTENERS": f"PLAINTEXT://{self.bootstrap}",
            "CONTROLLER_LISTENER_NAMES": "CONTROLLER",
            "LISTENER_SECURITY_PROTOCOL_MAP": "CONTROLLER:PLAINTEXT,PLAINTEXT:PLAINTEXT",
            "CONTROLLER_QUORUM_VOTERS": "1@localhost:19093",
            "OFFSETS_TOPIC_REPLICATION_FACTOR": "1",
            "GROUP_INITIAL_REBALANCE_DELAY_MS": "0",
            "AUTO_CREATE_TOPICS_ENABLE": "false",
        }
        kafka_flags = [
            option for key, value in kafka_env.items() for option in ("-e", f"KAFKA_{key}={value}")
        ]
        docker(
            "run",
            "-d",
            "--rm",
            "--pull=never",
            "--name",
            kafka_name,
            "-p",
            f"{self.bootstrap}:19092",
            *kafka_flags,
            "apache/kafka:3.9.1",
        )
        self.addCleanup(docker, "stop", "-t", "3", kafka_name)
        docker(
            "run",
            "-d",
            "--rm",
            "--pull=never",
            "--name",
            self.mongo_name,
            "-p",
            "127.0.0.1::27017",
            "mongo:8.0",
            "--setParameter",
            "ttlMonitorSleepSecs=1",
        )
        self.addCleanup(docker, "stop", "-t", "3", self.mongo_name)
        self.uri = "mongodb://" + docker("port", self.mongo_name, "27017/tcp")
        self.client = MongoClient(self.uri, timeoutMS=1000)
        self.addCleanup(self.client.close)
        self.collection = activity_collection(self.client)

        def mongo_ready():
            try:
                return self.client.server_info()["version"]
            except ConnectionFailure:
                return None

        version = until(mongo_ready, "MongoDB 기동 실패")
        self.collection.create_index([("user_id", 1), ("occurred_at", -1), ("_id", -1)])
        self.collection.create_index([("event_type", 1), ("occurred_at", -1), ("_id", -1)])
        self.collection.create_index("expires_at", expireAfterSeconds=0)
        self.config = {"bootstrap.servers": self.bootstrap, "log_level": 0}
        self.admin = AdminClient(self.config)
        self.producer = Producer(self.config | {"acks": "all"})
        self.probe = Consumer(self.config | {"group.id": GROUP, "enable.auto.commit": False})
        self.addCleanup(self.probe.close)
        self.add_topic(TOPIC, 6, 7)
        self.io = tempfile.TemporaryDirectory()
        self.addCleanup(self.io.cleanup)
        print(
            f"격리 환경 Kafka 3.9.1 KRaft, MongoDB {version}, 행동 토픽 6개 파티션, TTL 인덱스 0초"
        )

    def add_topic(self, topic, partitions, days):
        pending = self.admin.create_topics(
            [
                NewTopic(
                    topic,
                    partitions,
                    1,
                    config={
                        "retention.ms": str(days * 86_400_000),
                        "cleanup.policy": "delete",
                        "min.insync.replicas": "1",
                    },
                )
            ],
            request_timeout=30,
        )
        pending[topic].result()

    def start(self, name, crash=False):
        env = {name: value for name, value in os.environ.items() if not name.startswith("KAFKA_")}
        env.update(KAFKA_BOOTSTRAP_SERVERS=self.bootstrap, MONGODB_URI=self.uri)
        command = ["-c", CRASH_GATE] if crash else ["-m", "mongodb.activity"]
        logfile = Path(self.io.name) / f"{name}.log"
        with logfile.open("w") as output:
            process = subprocess.Popen(
                [sys.executable, *command], env=env, stdout=output, stderr=output
            )
        self.addCleanup(stop, process)
        return process, logfile

    def send(self, event, partition, invalid=False):
        actor = event["payload"].get("user_id", event["payload"].get("follower_id"))
        key = None if actor is None else str(actor).encode()
        delivery = []
        value = b"synthetic-invalid-payload" if invalid else json.dumps(event).encode()
        self.producer.produce(
            TOPIC,
            key=key,
            value=value,
            partition=partition,
            headers={
                "event_type": event["event_type"],
                "schema_version": str(event["schema_version"]),
            },
            on_delivery=lambda error, message: delivery.append((error, message)),
        )
        self.assertEqual(self.producer.flush(10), 0)
        self.assertIsNone(delivery[0][0])
        return delivery[0][1].offset()

    def offset(self, partition):
        return self.probe.committed([TopicPartition(TOPIC, partition)], timeout=5)[0].offset

    def test_real_storage_crash_expiration_mongo_outage_and_dlq(self):
        now = datetime.now(UTC)
        follow = example("follow.created")
        follow.update(
            event_id=str(uuid4()), occurred_at=timestamp(now), event_seq=MAX_ID, aggregate_id=MAX_ID
        )
        follow["payload"] = {"follower_id": MAX_ID - 1, "followee_id": MAX_ID}
        first = self.send(follow, 0)
        process, logfile = self.start("crash", crash=True)
        until(
            lambda: "commit-gate" in logfile.read_text(),
            "커밋 직전 중단 지점에 도달하지 못했습니다.",
        )
        stored = self.collection.find_one({"_id": follow["event_id"]})
        self.assertEqual(stored["user_id"].to_decimal(), Decimal(MAX_ID - 1))
        self.assertEqual(stored["event_seq"].to_decimal(), Decimal(MAX_ID))
        self.assertEqual(stored["aggregate_id"].to_decimal(), Decimal(MAX_ID))
        self.assertEqual(
            stored["expires_at"], datetime.fromisoformat(follow["occurred_at"]) + timedelta(days=30)
        )
        self.assertLess(self.offset(0), 0)
        process.kill()
        process.wait(timeout=5)
        self.assertLess(self.offset(0), 0)
        worker, worker_log = self.start("normal")
        until(lambda: self.offset(0) == first + 1, "재시작 후 오프셋 커밋 실패", timeout=70)
        again = self.send(follow, 0)
        until(lambda: self.offset(0) == again + 1, "동일 이벤트 재전송 커밋 실패")
        self.assertEqual(self.collection.count_documents({"_id": follow["event_id"]}), 1)
        self.assertEqual(self.collection.find_one({"_id": follow["event_id"]}), stored)
        print(
            "파티션 0 쓰기 직후 SIGKILL 전후 오프셋 미커밋, "
            f"재시작 후 {first + 1}, 재전송 후 {again + 1}, 문서 1건"
        )

        guest = example("search.completed")
        guest.update(
            event_id=str(uuid4()),
            occurred_at=timestamp(now - timedelta(days=31)),
            received_at=timestamp(now),
        )
        guest["payload"]["user_id"] = None
        old = guest | {
            "event_id": str(uuid4()),
            "received_at": timestamp(now - timedelta(days=30, seconds=1)),
        }
        expired = self.send(old, 1)
        until(lambda: self.offset(1) == expired + 1, "만료 이벤트 커밋 실패")
        self.assertIsNone(self.collection.find_one({"_id": old["event_id"]}))
        print(f"파티션 1 만료 이벤트 오프셋 {expired + 1}, 만료 문서 0건")

        docker("pause", self.mongo_name)
        try:
            blocked = self.send(guest, 1)
            following = guest | {"event_id": str(uuid4())}
            later = self.send(following, 1)
            until(
                lambda: "MongoDB 쓰기 또는 확인을 재시도합니다" in worker_log.read_text(),
                "MongoDB 장애 시 실제 재시도를 관측하지 못했습니다.",
            )
            self.assertEqual(self.offset(1), blocked)
            print(f"파티션 1 MongoDB 중단 중 오프셋 {self.offset(1)} 유지, 대기 레코드 2건")
        finally:
            docker("unpause", self.mongo_name)
        until(lambda: self.offset(1) == later + 1, "MongoDB 복구 후 두 레코드의 커밋 실패")
        guest_doc = self.collection.find_one({"_id": guest["event_id"]})
        self.assertIsNone(guest_doc["user_id"])
        self.assertEqual(
            guest_doc["expires_at"],
            datetime.fromisoformat(guest["received_at"]) + timedelta(days=30),
        )
        self.assertIsNotNone(self.collection.find_one({"_id": following["event_id"]}))
        print(f"파티션 1 MongoDB 재개 후 오프셋 {later + 1}, 비회원 문서 2건")

        invalid = self.send(guest, 2, invalid=True)
        new = guest | {"event_id": str(uuid4())}
        tail = self.send(new, 2)
        self.assertEqual(worker.wait(timeout=20), 1)
        self.assertLess(self.offset(2), 0)
        self.assertIsNone(self.collection.find_one({"_id": new["event_id"]}))
        self.add_topic(DLQ_TOPIC, 1, 14)
        resumed, _ = self.start("dlq")
        until(lambda: self.offset(2) == tail + 1, "DLQ 확인 후 후속 레코드 커밋 실패")
        self.assertIsNotNone(self.collection.find_one({"_id": new["event_id"]}))
        conflict = follow | {"payload": follow["payload"] | {"follower_id": MAX_ID - 2}}
        conflict_offset = self.send(conflict, 0)
        until(lambda: self.offset(0) == conflict_offset + 1, "충돌 레코드 커밋 실패")
        self.assertEqual(self.collection.find_one({"_id": follow["event_id"]}), stored)
        self.probe.assign([TopicPartition(DLQ_TOPIC, 0, 0)])
        quarantined = []
        for _ in range(2):
            entry = self.probe.poll(5)
            self.assertIsNotNone(entry)
            self.assertIsNone(entry.error())
            self.assertIsNone(entry.key())
            quarantined.append(json.loads(entry.value()))
        self.assertEqual(
            quarantined,
            [
                {"topic": TOPIC, "partition": 2, "offset": invalid, "error_type": "invalid_json"},
                {
                    "topic": TOPIC,
                    "partition": 0,
                    "offset": conflict_offset,
                    "error_type": "event_id_conflict",
                },
            ],
        )
        self.assertIsNone(resumed.poll())
        print(
            f"파티션 2 DLQ 미존재 시 미커밋, 생성 후 오프셋 {tail + 1}, "
            "메타데이터만 격리된 레코드 2건"
        )

        self.collection.insert_one(
            {"_id": "ttl-test", "expires_at": datetime.now(UTC) + timedelta(seconds=2)}
        )
        self.assertIsNotNone(self.collection.find_one({"_id": "ttl-test"}))
        until(
            lambda: self.collection.find_one({"_id": "ttl-test"}) is None,
            "MongoDB TTL 자동 삭제 실패",
        )
        print("TTL 대상 합성 문서 1건 자동 삭제")


if __name__ == "__main__":
    unittest.main(verbosity=2)
