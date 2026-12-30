"""격리 Docker 환경에서 OutboxWire가 Python 발행기와 같은 Kafka 레코드를 만드는지 확인한다.

MariaDB 10.11.14(binlog ROW) → Java 17 + Kafka Connect 3.9.2 + Debezium MariaDB 3.2.7.Final
→ Kafka 3.9.2.
저장소 루트에서 실행한다. 운영 서버에는 접속하지 않는다.

  KAFKA_HOME=<kafka_2.13-3.9.2 압축 해제 경로> \\
  DEBEZIUM_PLUGIN=<debezium-connector-mariadb 3.2.7.Final 플러그인 경로> \\
  tests/backend/.venv/bin/python infra/debezium/tests/isolated.py

infra/debezium/target/outbox-wire-1.3.0.jar를 먼저 빌드한다(README). 기준 행은
src/test/resources/tmi/wire-cases.json이며, 백엔드 ORM으로 저장한 뒤 다시 읽은 행에 Python 발행기의
message()를 적용한 값과 Connect가 보낸 레코드를 토픽·키·헤더·값 바이트 단위로 비교한다.
"""

import importlib.util
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[3]
JAR = ROOT / "infra/debezium/target/outbox-wire-1.3.0.jar"
CASES = json.loads(
    (ROOT / "infra/debezium/src/test/resources/tmi/wire-cases.json").read_text(encoding="utf-8")
)
SERVICE_TOPICS = (
    "tmi.posts.changed.v1",
    "tmi.comments.changed.v1",
    "tmi.chat.changed.v1",
    "tmi.activity.recorded.v1",
    "tmi.ops.recorded.v1",
)
RUN = uuid4().hex[:8]
PASSWORD = uuid4().hex  # 이 실행에서만 쓰는 임시 컨테이너 비밀번호


def docker(*args, timeout=60):
    return subprocess.check_output(["docker", *args], text=True, timeout=timeout).strip()


def free_port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def until(predicate, description, timeout=90):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            if result := predicate():
                return result
        except Exception:  # 아직 뜨는 중
            pass
        time.sleep(0.5)
    raise AssertionError(description)


def rest(port, method, path, body=None):
    request = urllib.request.Request(
        f"http://127.0.0.1:{port}{path}",
        method=method,
        data=None if body is None else json.dumps(body).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=10) as response:
        return json.loads(response.read() or b"null")


def main() -> int:
    kafka_home = Path(os.environ["KAFKA_HOME"])
    plugin = Path(os.environ["DEBEZIUM_PLUGIN"])
    assert (kafka_home / "libs/connect-api-3.9.2.jar").exists(), "Kafka 3.9.2 배포판이 필요합니다"
    assert (plugin / "debezium-connector-mariadb-3.2.7.Final.jar").exists()
    assert JAR.exists(), "먼저 mvn package로 JAR을 빌드하세요"
    work = Path(tempfile.mkdtemp(prefix="tmi-outbox-wire-"))
    cleanup = []
    try:
        return run(kafka_home, plugin, work, cleanup)
    finally:
        for step in reversed(cleanup):
            subprocess.run(step, capture_output=True, timeout=60)
        shutil.rmtree(work, ignore_errors=True)


def run(kafka_home, plugin, work, cleanup) -> int:
    network = f"tmi-wire-{RUN}"
    docker("network", "create", network)
    cleanup.append(["docker", "network", "rm", network])

    # MariaDB: 신규 설치 SQL과 CDC 전용 계정
    db_port = free_port()
    maria = f"tmi-wire-maria-{RUN}"
    docker(
        "run",
        "-d",
        "--rm",
        "--pull=never",
        "--name",
        maria,
        "--network",
        network,
        "--network-alias",
        "mariadb",
        "-p",
        f"127.0.0.1:{db_port}:3306",
        "-e",
        f"MARIADB_ROOT_PASSWORD={PASSWORD}",
        "-e",
        "TZ=UTC",
        "-v",
        f"{ROOT / 'database/schema/install.sql'}:/install.sql:ro",
        "mariadb:10.11.14",
        "--log-bin=binlog",
        "--binlog-format=ROW",
        "--binlog-row-image=FULL",
        "--server-id=1",
        "--default-time-zone=+00:00",
    )
    cleanup.append(["docker", "stop", "-t", "3", maria])
    sql = ["exec", "-i", maria, "mariadb", "-uroot", f"-p{PASSWORD}"]
    until(lambda: docker(*sql, "-N", "-e", "SELECT 1") == "1", "MariaDB 기동 실패")
    subprocess.run(
        ["docker", "exec", "-i", maria, "sh", "-c", f"mariadb -uroot -p{PASSWORD} < /install.sql"],
        check=True,
        timeout=120,
    )
    docker(
        *sql,
        "-e",
        (
            f"CREATE USER cdc@'%' IDENTIFIED BY '{PASSWORD}';"
            "GRANT SELECT ON tmi.event_outbox TO cdc@'%';"
            "GRANT RELOAD, SHOW DATABASES, REPLICATION SLAVE, REPLICATION CLIENT ON *.* TO cdc@'%';"
        ),
    )
    maria_version = docker(*sql, "-N", "-e", "SELECT VERSION()")

    # Kafka 3.9.2 KRaft. 컨테이너 안과 밖의 리스너를 나눈다.
    kafka_port = free_port()
    kafka = f"tmi-wire-kafka-{RUN}"
    env = {
        "NODE_ID": "1",
        "PROCESS_ROLES": "broker,controller",
        "LISTENERS": "INSIDE://:29092,OUTSIDE://:19092,CONTROLLER://:19093",
        "ADVERTISED_LISTENERS": f"INSIDE://kafka:29092,OUTSIDE://127.0.0.1:{kafka_port}",
        "INTER_BROKER_LISTENER_NAME": "INSIDE",
        "CONTROLLER_LISTENER_NAMES": "CONTROLLER",
        "LISTENER_SECURITY_PROTOCOL_MAP": "CONTROLLER:PLAINTEXT,INSIDE:PLAINTEXT,OUTSIDE:PLAINTEXT",
        "CONTROLLER_QUORUM_VOTERS": "1@localhost:19093",
        "OFFSETS_TOPIC_REPLICATION_FACTOR": "1",
        "TRANSACTION_STATE_LOG_REPLICATION_FACTOR": "1",
        "GROUP_INITIAL_REBALANCE_DELAY_MS": "0",
        "AUTO_CREATE_TOPICS_ENABLE": "false",
    }
    flags = [flag for key, value in env.items() for flag in ("-e", f"KAFKA_{key}={value}")]
    docker(
        "run",
        "-d",
        "--rm",
        "--pull=never",
        "--name",
        kafka,
        "--network",
        network,
        "--network-alias",
        "kafka",
        "-p",
        f"127.0.0.1:{kafka_port}:19092",
        *flags,
        "apache/kafka:3.9.2",
    )
    cleanup.append(["docker", "stop", "-t", "3", kafka])

    from confluent_kafka import Consumer
    from confluent_kafka.admin import AdminClient, NewTopic

    bootstrap = f"127.0.0.1:{kafka_port}"
    admin = AdminClient({"bootstrap.servers": bootstrap, "log_level": 0})
    until(lambda: admin.list_topics(timeout=2).brokers, "Kafka 기동 실패")
    compact = {"cleanup.policy": "compact"}
    # infra/kafka/create-topics.sh와 같은 파티션 수
    topics = [NewTopic(name, 3 if "ops" in name else 6, 1) for name in SERVICE_TOPICS]
    topics += [
        NewTopic("connect.config", 1, 1, config=compact),
        NewTopic("connect.offset", 1, 1, config=compact),
        NewTopic("connect.status", 1, 1, config=compact),
        NewTopic("__debezium-heartbeat.tmi-outbox-cdc", 1, 1),
        NewTopic(
            "tmi-outbox-cdc.schema-history",
            1,
            1,
            config={"retention.ms": "-1", "retention.bytes": "-1"},
        ),
    ]
    for future in admin.create_topics(topics, request_timeout=30).values():
        future.result()

    # 백엔드 ORM으로 경계 전 행을 하나 저장한다.
    os.environ["DATABASE_URL"] = (
        f"mysql+pymysql://root:{PASSWORD}@127.0.0.1:{db_port}/tmi?charset=utf8mb4"
    )
    sys.path.insert(0, str(ROOT / "services/sns/backend"))
    from sqlalchemy import select, text, update
    from sqlalchemy.orm import Session

    from tmi_sns.common.outbox import write_event
    from tmi_sns.db.session import engine
    from tmi_sns.modules.events.models import EventOutbox

    spec = importlib.util.spec_from_file_location(
        "publisher", ROOT / "data-pipelines/ingestion/kafka/publisher.py"
    )
    publisher = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(publisher)

    with Session(engine) as db:
        before = write_event(db, "post.created", "post", 1, {"post_id": 1, "author_id": 1}, 2)
        db.commit()
        before_id = before.id
        boundary = db.scalar(
            text(
                "SELECT AUTO_INCREMENT FROM information_schema.TABLES "
                "WHERE TABLE_SCHEMA='tmi' AND TABLE_NAME='event_outbox'"
            )
        )

    # Java 17 + Connect 3.9.2. 변환기 JAR은 MariaDB 플러그인 디렉터리에 둔다.
    plugins = work / "plugins/debezium-connector-mariadb"
    shutil.copytree(plugin, plugins)
    for old in plugins.glob("outbox-wire-*.jar"):
        old.unlink()
    shutil.copy(JAR, plugins)
    (work / "connect.properties").write_text(
        "\n".join(
            [
                "bootstrap.servers=kafka:29092",
                f"group.id=tmi-wire-{RUN}",
                "listeners=http://0.0.0.0:8083",
                "config.storage.topic=connect.config",
                "offset.storage.topic=connect.offset",
                "status.storage.topic=connect.status",
                "config.storage.replication.factor=1",
                "offset.storage.replication.factor=1",
                "status.storage.replication.factor=1",
                "key.converter=org.apache.kafka.connect.storage.StringConverter",
                "value.converter=org.apache.kafka.connect.converters.ByteArrayConverter",
                "plugin.path=/srv/plugins",
                "offset.flush.interval.ms=1000",
            ]
        )
        + "\n"
    )
    connect_port = free_port()
    connect = f"tmi-wire-connect-{RUN}"
    docker(
        "run",
        "-d",
        "--rm",
        "--pull=never",
        "--name",
        connect,
        "--network",
        network,
        "-p",
        f"127.0.0.1:{connect_port}:8083",
        "-v",
        f"{kafka_home}:/srv/kafka:ro",
        "-v",
        f"{work / 'plugins'}:/srv/plugins:ro",
        "-v",
        f"{work / 'connect.properties'}:/srv/connect.properties:ro",
        "-e",
        "KAFKA_HEAP_OPTS=-Xms128m -Xmx512m",
        "--entrypoint",
        "/srv/kafka/bin/connect-distributed.sh",
        "maven:3.9-eclipse-temurin-17",
        "/srv/connect.properties",
    )
    cleanup.append(["docker", "stop", "-t", "5", connect])
    plugins_seen = until(
        lambda: rest(connect_port, "GET", "/connector-plugins?connectorsOnly=false"),
        "Connect 기동 실패",
        timeout=120,
    )
    java = subprocess.run(
        ["docker", "exec", connect, "java", "-version"], capture_output=True, text=True
    ).stderr.splitlines()[0]
    versions = {p["class"]: p.get("version") for p in plugins_seen}
    debezium = versions["io.debezium.connector.mariadb.MariaDbConnector"]
    assert "tmi.OutboxWire" in versions, versions
    print(
        f"Connect {rest(connect_port, 'GET', '/')['version']}, {java}, "
        f"MariaDB {maria_version}, Debezium {debezium}"
    )

    config = json.loads((ROOT / "infra/debezium/connector.json").read_text())
    config |= {
        "database.hostname": "mariadb",
        "database.port": "3306",
        "database.user": "cdc",
        "database.password": PASSWORD,
        "database.server.id": "5401",
        "schema.history.internal.kafka.bootstrap.servers": "kafka:29092",
        "transforms.outbox.minimum.id": str(boundary),
        "transforms.outbox.all.minimum.id": str(boundary),
    }
    rest(connect_port, "PUT", "/connectors/tmi-outbox-cdc/config", config)
    until(
        lambda: (
            rest(connect_port, "GET", "/connectors/tmi-outbox-cdc/status")["tasks"][0]["state"]
            == "RUNNING"
        ),
        "커넥터 태스크가 RUNNING이 아님",
        timeout=120,
    )
    until(
        lambda: rest(connect_port, "GET", "/connectors/tmi-outbox-cdc/offsets")["offsets"],
        "시작 오프셋이 기록되지 않음",
        timeout=60,
    )

    # 기준 행을 백엔드 ORM으로 저장한다(세 백엔드 공통 json_serializer).
    ids = {}
    with Session(engine) as db:
        for case in CASES:
            row = case["row"]
            event = EventOutbox(
                event_id=str(uuid4()),
                event_type=row["event_type"],
                schema_version=row["schema_version"],
                aggregate_type=row["aggregate_type"],
                aggregate_id=int(row["aggregate_id"]),
                payload=json.loads(row["payload"]),
                occurred_at=datetime.fromtimestamp(row["occurred_at_ms"] / 1000, UTC).replace(
                    tzinfo=None
                ),
            )
            if "activity_event" in event.payload:
                event.payload["activity_event"]["event_id"] = event.event_id
            db.add(event)
            db.flush()
            ids[event.id] = case["name"]
        db.commit()

    # 저장한 행을 다시 읽어 Python 발행기 기준값을 만든다.
    expected = {}
    with engine.connect() as db:
        stored = {}
        for row in db.execute(select(EventOutbox.__table__).where(EventOutbox.id.in_(list(ids)))):
            stored[row.id] = db.scalar(
                text("SELECT payload FROM event_outbox WHERE id = :id"), {"id": row.id}
            )
            if publisher.skipped(row) is None:
                expected[row.id] = publisher.message(row)
                if "activity_event" in row.payload:
                    # FastAPI 직접 발행(KafkaSink.send)의 값
                    direct = json.dumps(
                        row.payload["activity_event"], ensure_ascii=False, separators=(",", ":")
                    ).encode()
                    assert expected[row.id]["value"] == direct, ids[row.id]
    for raw in stored.values():
        assert json.dumps(json.loads(raw), ensure_ascii=False, separators=(",", ":")) == raw

    # 확인 기록과 보관 정리를 흉내 낸다. UPDATE·DELETE는 발행되면 안 된다.
    with Session(engine) as db:
        db.execute(update(EventOutbox).values(published_at=datetime.now(UTC).replace(tzinfo=None)))
        db.execute(EventOutbox.__table__.delete().where(EventOutbox.id == before_id))
        db.commit()

    consumer = Consumer(
        {
            "bootstrap.servers": bootstrap,
            "group.id": f"tmi-wire-check-{RUN}",
            "auto.offset.reset": "earliest",
            "enable.auto.commit": False,
        }
    )
    consumer.subscribe(list(SERVICE_TOPICS))
    received, deadline, quiet_until = {}, time.monotonic() + 90, None
    while time.monotonic() < deadline:
        record = consumer.poll(0.5)
        if record is None:
            if len(received) >= len(expected):
                quiet_until = quiet_until or time.monotonic() + 5  # 늦게 오는 여분이 없는지 본다.
                if time.monotonic() >= quiet_until:
                    break
            continue
        assert record.error() is None, record.error()
        headers = dict(record.headers() or ())
        row_id = int(headers["outbox_id"])
        assert row_id not in received, f"중복 {ids.get(row_id, row_id)}"
        received[row_id] = record
    consumer.close()

    assert set(received) == set(expected), sorted(
        ids.get(i, i) for i in set(received) ^ set(expected)
    )
    per_topic = {}
    for row_id, message in expected.items():
        record = received[row_id]
        name = ids[row_id]
        headers = dict(record.headers())
        assert record.topic() == message["topic"], name
        assert (None if record.key() is None else record.key().decode()) == message["key"], name
        assert record.value() == message["value"], name
        for header, value in message["headers"].items():
            assert headers[header] == value.encode(), name
        assert headers["outbox_event_id"] == str(json.loads(record.value())["event_id"]).encode(), (
            name
        )
        per_topic[record.topic()] = per_topic.get(record.topic(), 0) + 1
    print(f"기준 행 {len(ids)}건, Kafka 레코드 {len(received)}건이 Python 값과 바이트 일치")
    print(f"건너뛴 행 {len(ids) - len(expected)}건, 경계 전 행·UPDATE·DELETE 발행 0건")
    for topic, count in sorted(per_topic.items()):
        print(f"  {topic}: {count}건")

    # 운영 표본 검사 스크립트(verify_wire.py)도 같은 결과를 내는지 본다.
    spec = importlib.util.spec_from_file_location(
        "verify_wire", ROOT / "infra/debezium/verify_wire.py"
    )
    verify = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(verify)
    with engine.connect() as db:
        picked = verify.sample(db, publisher, boundary, 3)
    lines = verify.compare(picked, verify.fetch({"bootstrap.servers": bootstrap}, picked, 60))
    assert len(lines) == len(ids) and not [line for line in lines if line.startswith("FAIL")], lines
    print(f"verify_wire.py 표본 {len(lines)}건 OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
