"""임시 SQLite Outbox → 로컬 Kafka → Logstash → 격리 HTTPS ES를 검증한다."""

import json
import os
import socket
import subprocess
import sys
import time
from contextlib import contextmanager
from datetime import datetime
from unittest.mock import patch

from confluent_kafka import ConsumerGroupTopicPartitions
from confluent_kafka.admin import AdminClient, NewTopic
from integration import Elasticsearch, search, validate, wait_until
from runtime import BASE, KINDS, TEST_GROUP, example, logstash, read_lines, source
from sqlalchemy import create_engine, select

TOPIC = "tmi.posts.changed.v1"


def docker(*args):
    return subprocess.check_output(["docker", *args], text=True, timeout=40).strip()


@contextmanager
def broker():
    endpoint = os.getenv("DOCKER_HOST")
    if os.getenv("DOCKER_CONTEXT") or not endpoint:
        endpoint = docker(
            "context", "inspect", "--format", "{{.Endpoints.docker.Host}}"
        )
    if not endpoint.startswith("unix://"):
        raise RuntimeError("로컬 Docker 소켓이 필요합니다")
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        address = f"127.0.0.1:{probe.getsockname()[1]}"
    settings = {
        "NODE_ID": "1",
        "PROCESS_ROLES": "broker,controller",
        "LISTENERS": "PLAINTEXT://:19092,CONTROLLER://:19093",
        "ADVERTISED_LISTENERS": f"PLAINTEXT://{address}",
        "CONTROLLER_LISTENER_NAMES": "CONTROLLER",
        "LISTENER_SECURITY_PROTOCOL_MAP": "CONTROLLER:PLAINTEXT,PLAINTEXT:PLAINTEXT",
        "CONTROLLER_QUORUM_VOTERS": "1@localhost:19093",
        "OFFSETS_TOPIC_REPLICATION_FACTOR": "1",
        "GROUP_INITIAL_REBALANCE_DELAY_MS": "0",
        "AUTO_CREATE_TOPICS_ENABLE": "false",
    }
    flags = [
        flag
        for key, value in settings.items()
        for flag in ("-e", f"KAFKA_{key}={value}")
    ]
    container = docker(
        "run",
        "-d",
        "--rm",
        "--pull=never",
        "-p",
        f"{address}:19092",
        *flags,
        "apache/kafka:3.9.1",
    )
    try:
        admin = AdminClient({"bootstrap.servers": address, "log_level": 0})
        admin.create_topics([NewTopic(TOPIC, 6, 1)], request_timeout=30)[TOPIC].result()
        yield address, admin
    finally:
        docker("stop", "-t", "5", container)


def publish(db, publisher, producer, event):
    table = publisher.EventOutbox.__table__
    row = event.copy()
    row["id"] = row.pop("event_seq")
    row["occurred_at"] = datetime.fromisoformat(row["occurred_at"]).replace(tzinfo=None)
    db.execute(table.insert().values(**row))
    db.commit()
    start = time.monotonic()
    result = publisher.publish_batch(
        db, producer, lambda: time.monotonic() - start > 15
    )
    assert result == (1, 0)
    assert db.scalar(select(table.c.published_at).where(table.c.id == row["id"]))
    db.commit()
    return start


def verify(root):
    es = Elasticsearch()
    with broker() as (address, admin):
        verify_pipeline(root, es, address)
        # 이번에 생성한 빈 토픽에서 거부 1건과 정상 6건의 소비 위치를 확인한다.
        offsets = (
            admin.list_consumer_group_offsets(
                [ConsumerGroupTopicPartitions(TEST_GROUP)], request_timeout=10
            )[TEST_GROUP]
            .result()
            .topic_partitions
        )
        assert all(p.topic == TOPIC and p.offset >= 0 and not p.error for p in offsets)
        assert sum(p.offset for p in offsets) == 1 + len(KINDS)
        print("PASS Kafka 그룹 커밋 7건", flush=True)


def verify_pipeline(root, es, address):
    # 발행기를 가져올 때 개발자의 DB·Kafka 설정을 읽지 않는다.
    sys.path.insert(0, str(BASE.parents[1] / "data-pipelines/ingestion/kafka"))
    with patch.dict(os.environ, {"KAFKA_BOOTSTRAP_SERVERS": address}, clear=True):
        import publisher

    if publisher.engine is not None or publisher.client_config() != {
        "bootstrap.servers": address,
        "security.protocol": "PLAINTEXT",
    }:
        raise RuntimeError("격리 발행기 설정 확인 필요")
    engine = create_engine("sqlite://")
    publisher.EventOutbox.__table__.create(engine)
    with (
        engine.connect() as db,
        es.temporary_index() as index,
        publisher.connect() as producer,
    ):
        with logstash(
            root,
            bootstrap=address,
            index=index,
            url=es.url,
            ca=es.ca,
            password=es.password,
            persisted=True,
        ):
            # 키가 다른 첫 레코드의 격리를 기다려 기동 시간을 측정에서 제외한다.
            producer.produce(TOPIC, key="0", value=json.dumps(example("created")))
            pending = producer.flush(12)
            assert not pending
            rejected = root / "failed.jsonl"
            wait_until(
                lambda: rejected.exists() and rejected.stat().st_size, timeout=90
            )
            for kind in KINDS[:-1]:
                event = example(kind)
                start = publish(db, publisher, producer, event)
                validate(es, index, event)
                elapsed = time.monotonic() - start
                print(f"{kind} 검색 확인 {elapsed:.2f}초", flush=True)
                assert elapsed <= 5, kind

            # 최초 적재 예제는 별도 글에 적용해 삭제한 글의 버전을 보존한다.
            captured = example("captured")
            captured["aggregate_id"] = captured["payload"]["post_id"] = 50606
            publish(db, publisher, producer, captured)
            wait_until(lambda: search(es, index) == [("50606", captured["event_seq"])])
            assert es.request("GET", index + "/_doc/50606")["_source"] == source(
                captured
            )
            assert es.request("GET", index + "/_doc/50605")["_source"] == source(
                example("deleted")
            )

        [error] = read_lines(rejected)
        assert error["code"] == "message_key" and error["offset"] == 0
        assert error["topic"] == TOPIC and 0 <= error["partition"] < 6
        assert not list((root / "dlq").rglob("*.log"))
        print(
            "PASS Kafka 키·오프셋, 게시물 변경, 최초 적재 예제, 오류 격리", flush=True
        )
