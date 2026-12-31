"""임시 포트와 새 로컬 Docker 컨테이너를 쓰는 적재 시험 환경."""

import json
import os
import socket
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from time import monotonic, sleep
from uuid import uuid4

from confluent_kafka import Consumer, Producer, TopicPartition
from confluent_kafka.admin import AdminClient, NewTopic
from pymongo import MongoClient
from pymongo.errors import ConnectionFailure

CRASH_GATE = """
import signal
import importlib
import sys

from mongodb import consumer

make_consumer = consumer.consumer_client

class CommitGate:
    def __init__(self, *args):
        self.client = make_consumer(*args)

    def __getattr__(self, name):
        return getattr(self.client, name)

    def commit(self, **kwargs):
        print("commit-gate", flush=True)
        signal.pause()

consumer.consumer_client = CommitGate
raise SystemExit(importlib.import_module(sys.argv[1]).main())
"""


def docker(*args):
    return subprocess.check_output(["docker", *args], text=True, timeout=30).strip()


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


class IsolatedStack(unittest.TestCase):
    topic_days = 7

    def setUp(self):
        endpoint = os.environ.get("DOCKER_HOST")
        if os.environ.get("DOCKER_CONTEXT") or not endpoint:
            endpoint = docker("context", "inspect", "--format", "{{.Endpoints.docker.Host}}")
        self.assertTrue(endpoint.startswith("unix://"), "로컬 Docker 소켓이 필요합니다.")
        run_id = uuid4().hex[:10]
        kafka_name = f"tmi-{self.component}-test-kafka-{run_id}"
        self.mongo_name = f"tmi-{self.component}-test-mongo-{run_id}"
        network = f"tmi-{self.component}-test-{run_id}"
        docker("network", "create", network)
        self.addCleanup(docker, "network", "rm", network)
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
            "--network",
            network,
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
            "--network",
            network,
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

        def mongo_ready():
            try:
                return self.client.server_info()["version"]
            except ConnectionFailure:
                return None

        version = until(mongo_ready, "MongoDB 기동 실패")
        self.config = {"bootstrap.servers": self.bootstrap, "log_level": 0}
        self.admin = AdminClient(self.config)
        self.producer = Producer(self.config | {"acks": "all"})
        self.probe = Consumer(self.config | {"group.id": self.group, "enable.auto.commit": False})
        self.addCleanup(self.probe.close)
        self.add_topic(self.topic, 6, self.topic_days)
        self.io = tempfile.TemporaryDirectory()
        self.addCleanup(self.io.cleanup)
        print(f"격리 환경 Kafka 3.9.1 KRaft, MongoDB {version}, {self.topic} 6개 파티션")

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

    def start(self, name, crash=False, *, component=None):
        env = {name: value for name, value in os.environ.items() if not name.startswith("KAFKA_")}
        env.update(KAFKA_BOOTSTRAP_SERVERS=self.bootstrap, MONGODB_URI=self.uri)
        module = f"mongodb.{component or self.component}"
        command = ["-c", CRASH_GATE, module] if crash else ["-m", module]
        logfile = Path(self.io.name) / f"{name}.log"
        with logfile.open("w") as output:
            process = subprocess.Popen(
                [sys.executable, *command], env=env, stdout=output, stderr=output
            )
        self.addCleanup(stop, process)
        return process, logfile

    def produce(self, event, partition, key, invalid=False, *, topic=None):
        delivery = []
        value = b"synthetic-invalid-payload" if invalid else json.dumps(event).encode()
        self.producer.produce(
            topic or self.topic,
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
        return self.probe.committed([TopicPartition(self.topic, partition)], timeout=5)[0].offset
