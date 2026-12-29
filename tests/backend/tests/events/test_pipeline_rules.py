"""파이프라인 경보(infra/monitoring/tmi-pipeline.rules.yml)가 실제로 켜는 것의 이름을 쓰는지 본다.

이름이 어긋나면 경보가 조용히 울리지 않는다. 울리는 시각은 promtool로 시험한다.
"""

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
RULES = (ROOT / "infra/monitoring/tmi-pipeline.rules.yml").read_text(encoding="utf-8")
PUBLISHER = (ROOT / "data-pipelines/ingestion/kafka/publisher.py").read_text(encoding="utf-8")


def test_publisher_unit_exists():
    units = set(re.findall(r'name="([^"]+\.service)"', RULES))
    assert units == {"tmi-outbox-publisher.service"}
    assert all((ROOT / "infra/systemd" / unit).exists() for unit in units)


def test_heartbeat_topic_is_the_connector_s():
    connector = json.loads((ROOT / "infra/debezium/connector.json").read_text(encoding="utf-8"))
    assert f'topic="__debezium-heartbeat.{connector["topic.prefix"]}"' in RULES
    # 2분 안에 신호가 여러 번 와야 멈춘 것을 구별한다.
    assert 0 < int(connector["heartbeat.interval.ms"]) <= 30_000


def test_watched_groups_and_topics_are_the_ones_in_use():
    down, delayed = re.findall(r'consumergroup=~"([^"]+)"', RULES)
    consumers = (ROOT / "data-pipelines/ingestion/mongodb").rglob("*.py")
    mongo = set(
        re.findall(r'"(tmi-mongo-[a-z]+)"', "".join(p.read_text("utf-8") for p in consumers))
    )
    running = {"tmi-mongo-comments", "tmi-mongo-chat", "tmi-mongo-activity"}
    assert running <= mongo
    assert all(re.fullmatch(down, group) for group in running | {"tmi-es-posts"})
    ack = re.search(r'CDC_ACK_GROUP = "([^"]+)"', PUBLISHER)[1]
    assert all(re.fullmatch(delayed, group) for group in running | {"tmi-es-posts", ack})
    topics = set(re.findall(r'topic="(tmi\.[^"]+)"', RULES))
    spec = (ROOT / "docs/design/kafka-event-spec.md").read_text(encoding="utf-8")
    assert topics and all(topic in spec for topic in topics)


def test_webhook_address_is_not_in_the_repository():
    config = (ROOT / "infra/monitoring/alertmanager.yml").read_text(encoding="utf-8")
    assert re.findall(r"webhook_url: (.+)", config) == ['"<디스코드 웹훅 주소>"']
