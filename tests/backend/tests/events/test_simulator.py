"""가상 이벤트 도구(simulation/events)의 형식과 대조 결과 (#257)."""

import json
import sys
from collections import Counter
from datetime import UTC, date, datetime
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID

import pytest

from tmi_sns.common.event_log import client_config
from tmi_sns.core.config import load_settings
from tmi_sns.modules.events import service
from tmi_sns.modules.events.schemas import EventBatch

sys.path.insert(0, str(Path(__file__).resolve().parents[4] / "simulation/events"))
import check_events  # noqa: E402
import make_events  # noqa: E402
import send_events  # noqa: E402

DAY = date(2026, 12, 22)  # 화요일


def persona(number: int, kind: str) -> dict:
    return {
        "persona_id": f"P{number}",
        "활동_유형": kind,
        "활동_요일_cron": "1-5",
        "쉬는날_요일_cron": "0,6",
        "활동창": "08:00–09:00",
        "쉬는날_창": "",
        "결석_확률": "0",
        "시각_흔들기_분": "10",
    }


def events(people: int = 6, users: int | None = None, seed: int = 1) -> list[dict]:
    kinds = list(make_events.HABITS)
    personas = [persona(n, kinds[n % len(kinds)]) for n in range(people)]
    posts = make_events.make_posts(300, seed)
    made = make_events.generate(personas, users or people, DAY, posts, seed)
    return [message for _, rows in made for _, message in rows]


@pytest.fixture(scope="module")
def day() -> list[dict]:
    return events()


@pytest.fixture
def day_file(tmp_path, day) -> Path:
    path = tmp_path / "day.jsonl"
    path.write_text("".join(json.dumps(event) + "\n" for event in day), encoding="utf-8")
    return path


def test_same_settings_make_same_events(day):
    assert events() == day
    assert events(seed=2) != day
    # 인원을 줄여도 남은 사람의 하루는 그대로다.
    fewer = events(people=6, users=3)
    assert fewer == day[: len(fewer)]


def test_events_are_what_the_server_would_send(day, monkeypatch):
    """화면 모양으로 바꿔 수집 API에 넣으면 거절 없이 같은 메시지가 나온다."""
    out: list[dict] = []
    monkeypatch.setattr(service, "publish", lambda message, key: out.append(message) or True)
    lines = (json.dumps(event) for event in day)
    sent = []
    for batch in send_events.batches(lines):
        assert len(batch) <= send_events.BATCH
        body = EventBatch.model_validate(send_events.api_body(batch, datetime.now(UTC)))
        result = service.collect(body, batch[0]["payload"]["user_id"])
        assert result.rejected == 0
        sent += batch
    assert {event["event_type"] for event in sent} == {
        "post.exposed",
        "post.viewed",
        "video.watched",
    }
    for made, message in zip(sent, out, strict=True):
        changed = {"occurred_at", "received_at"}
        assert {k: v for k, v in made.items() if k not in changed} == {
            k: v for k, v in message.items() if k not in changed
        }
        assert made.keys() == message.keys()


def test_simulated_events_are_marked(day):
    for event in day:
        assert event["payload"]["user_id"] > make_events.FAKE_ID
        assert event["payload"]["post_id"] > make_events.FAKE_ID
        if event["event_type"] == "like.added":
            assert "session_id" not in event and event["event_seq"]
        else:
            assert check_events.is_simulated(event)
            assert UUID(event["session_id"]).version == 4
    # 동영상은 그 글을 본 노출과, 상세 열기는 상세를 본 노출과 번호가 같다.
    seen = {e["payload"]["impression_id"] for e in day if e["event_type"] == "post.exposed"}
    linked = [e for e in day if e["event_type"] in ("video.watched", "post.viewed")]
    assert linked and all(e["payload"]["impression_id"] in seen for e in linked)


def test_habits_differ_by_type():
    people = [persona(n, kind) for kind in ("CURATOR", "TALKER") for n in range(40)]
    for n, p in enumerate(people):
        p["persona_id"] = f"P{n}"
    made = make_events.generate(people, 80, DAY, make_events.make_posts(300, 1), 1)
    dwell: dict[str, list[int]] = {"CURATOR": [], "TALKER": []}
    for kind, rows in made:
        dwell[kind] += [
            m["payload"]["visible_ms"] for _, m in rows if m["event_type"] == "post.exposed"
        ]
    middle = {kind: sorted(ms)[len(ms) // 2] for kind, ms in dwell.items()}
    skipped = {kind: sum(m < 500 for m in ms) / len(ms) for kind, ms in dwell.items()}
    assert middle["CURATOR"] > 2 * middle["TALKER"]
    assert skipped["CURATOR"] < skipped["TALKER"]


def test_production_is_refused(day_file):
    for topic in ("tmi.activity.recorded.v1", "tmi.posts.changed.v1"):
        for brokers in ("kafka.example:9093", "localhost:9092,kafka.example:9093"):
            with pytest.raises(SystemExit):
                send_events.check_topic(topic, brokers)
            with pytest.raises(SystemExit):
                list(check_events.from_kafka(brokers, topic))
        send_events.check_topic(topic, "localhost:9092, 127.0.0.1:9093")  # 이 PC의 Kafka
    for host in ("https://mytmi.kro.kr", "http://192.168.0.205:8000"):
        with pytest.raises(SystemExit):
            send_events.check_host(host, None)
    send_events.check_host("http://localhost:8000", None)
    send_events.check_host("http://test-api:8000", "test-api")


@pytest.fixture
def kafka_env(monkeypatch):
    for name in ("SECURITY_PROTOCOL", "SASL_MECHANISM", "USERNAME", "PASSWORD", "CA_FILE"):
        monkeypatch.delenv(f"KAFKA_{name}", raising=False)
    return lambda **values: [monkeypatch.setenv(f"KAFKA_{k}", v) for k, v in values.items()]


def test_kafka_login_matches_backend(kafka_env, monkeypatch):
    """같은 환경 변수를 넣으면 백엔드와 같은 접속 설정이 나온다."""
    monkeypatch.setenv("KAFKA_BOOTSTRAP_SERVERS", "kafka:9093")
    assert send_events.connection("kafka:9093") == client_config(load_settings())
    kafka_env(SECURITY_PROTOCOL="SASL_SSL", USERNAME="sim", PASSWORD="test", CA_FILE="ca.pem")
    assert send_events.connection("kafka:9093") == client_config(load_settings())
    kafka_env(SASL_MECHANISM="PLAIN")
    config = send_events.connection("kafka:9093")
    assert config == client_config(load_settings())
    assert config["sasl.mechanism"] == "PLAIN" and config["ssl.ca.location"] == "ca.pem"


def test_kafka_password_is_asked_when_missing(kafka_env, monkeypatch):
    monkeypatch.setattr(send_events, "getpass", lambda prompt: "typed")
    kafka_env(USERNAME="sim")
    with pytest.raises(SystemExit):  # 계정만 넣고 접속 방식을 빠뜨림
        send_events.connection("kafka:9093")
    kafka_env(SECURITY_PROTOCOL="SASL_SSL")
    assert send_events.connection("kafka:9093")["sasl.password"] == "typed"
    kafka_env(USERNAME="")
    with pytest.raises(SystemExit):
        send_events.connection("kafka:9093")


def test_tunnel_to_shared_kafka_is_refused():
    """이 PC의 주소로 접속해도 브로커가 알려 준 주소가 다르면 보내지 않는다."""
    metadata = SimpleNamespace(brokers={1: SimpleNamespace(host="kafka.example", port=9093)})
    producer = SimpleNamespace(list_topics=lambda topic, timeout: metadata)
    with pytest.raises(SystemExit, match="운영 토픽"):
        send_events.check_ready(producer, "tmi.chat.changed.v1")


def test_unreachable_kafka_stops_before_sending():
    from confluent_kafka import Producer

    producer = Producer({"bootstrap.servers": "127.0.0.1:1", "log_level": 0})
    with pytest.raises(SystemExit, match="보낼 수 없습니다"):
        send_events.check_ready(producer, "tmi.sim.activity.v1", timeout=1)


def test_kafka_round_trip(day_file, day, kafka_env):
    """라이브러리의 가짜 브로커로 보내고 다시 읽어 대조한다."""
    from confluent_kafka import Producer

    producer = Producer({"test.mock.num.brokers": 1})
    brokers = ",".join(f"{b.host}:{b.port}" for b in producer.list_topics().brokers.values())
    topic = "tmi.sim.activity.v1"
    send_events.check_ready(producer, topic)
    with send_events.sent_log(day_file).open("w", encoding="utf-8") as log:
        result = send_events.to_kafka(
            send_events.lines(day_file, None),
            producer,
            topic,
            lambda *row: log.write(",".join(map(str, row)) + "\n"),
        )
    assert result.pop("p95 ms") >= 0
    assert result == {"보냄": len(day)}
    sent = check_events.read_sent(day_file)
    table, strange = check_events.compare(sent, check_events.from_kafka(brokers, topic))
    assert strange == 0
    assert {row[0]: row[1] for row in table[:-1]} == Counter(e["event_type"] for e in day)
    assert table[-1][:7] == ("전체", len(day), len(day), 0, "0.000%", 0, "0.000%")


def test_compare_finds_loss_duplicates_and_delay():
    sent = {f"e{n}": ("post.viewed", 1000) for n in range(4)}
    received = [
        ("e0", 1010, True),
        ("e1", 1500, True),
        ("e1", 9999, True),  # 두 번 저장된 것은 처음 도착한 시각만 본다
        ("e2", 1020, True),
        ("old", 1, True),
        ("real", 1, False),
    ]
    [row, total], strange = check_events.compare(sent, received)
    expected = (4, 3, 1, "25.000%", 1, "25.000%", "20ms", "20ms", "500ms")
    assert row == ("post.viewed", *expected) and total == ("전체", *expected)
    assert strange == 1


def test_mongo_documents_are_read():
    stored = datetime(2026, 1, 1, tzinfo=UTC)

    class Collection:
        def find(self, query, fields):
            return [
                {
                    "_id": "e0",
                    "session_id": "feed0257-x",
                    "stored_at": stored,
                },
                {"_id": "e1", "session_id": "0c9f"},
            ]

    rows = list(check_events.from_mongo(Collection()))
    assert rows == [("e0", 1767225600000, True), ("e1", None, False)]
