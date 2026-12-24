"""파이프라인 감시(data-pipelines/ingestion/kafka/monitor.py)."""

import importlib.util
import re
from datetime import timedelta
from pathlib import Path

import pytest
from sqlalchemy.orm import Session

from app.common.outbox import write_event
from app.db.base import utcnow

ROOT = Path(__file__).resolve().parents[3]


def load(name):
    path = ROOT / f"data-pipelines/ingestion/kafka/{name}.py"
    spec = importlib.util.spec_from_file_location(f"kafka_{name}", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


monitor = load("monitor")
pytestmark = pytest.mark.any_event


def read(engine):
    with engine.connect() as db:
        return {name: value for name, _, value in monitor.outbox(db)}


def test_outbox_counts_only_what_is_waiting(engine):
    empty = {"tmi_outbox_pending": 0, "tmi_outbox_oldest_seconds": 0, "tmi_outbox_rejected": 0}
    assert read(engine) == empty
    now = utcnow()
    with Session(engine) as db:
        sent, old, rejected = (write_event(db, "like.added", "post", 1, {}) for _ in range(3))
        sent.occurred_at, sent.published_at = now - timedelta(days=1), now
        sent.last_error = "skipped: schema_version 1"
        old.occurred_at = now - timedelta(minutes=6)
        rejected.last_error = "TOPIC_AUTHORIZATION_FAILED"
        db.commit()
    found = read(engine)
    assert (found["tmi_outbox_pending"], found["tmi_outbox_rejected"]) == (2, 1)
    assert 360 <= found["tmi_outbox_oldest_seconds"] < 370


def test_a_failed_source_is_reported_without_its_values(caplog):
    def broken():
        raise RuntimeError("비밀번호")

    text = monitor.render(
        monitor.collect({"mariadb": lambda: [("tmi_outbox_pending", {}, 3)], "kafka": broken})
    )
    assert 'tmi_pipeline_source_up{source="mariadb"} 1.0' in text
    assert 'tmi_pipeline_source_up{source="kafka"} 0.0' in text
    assert "tmi_outbox_pending{} 3.0" in text and "kafka_consumergroup" not in text
    assert text.count("# TYPE tmi_pipeline_source_up gauge") == 1
    assert "비밀번호" not in caplog.text


def test_watches_the_lock_the_publisher_holds():
    assert monitor.PUBLISHER_LOCK == load("publisher").LOCK_NAME


def test_rules_and_dashboard_use_metrics_the_monitor_exports():
    source = (ROOT / "data-pipelines/ingestion/kafka/monitor.py").read_text(encoding="utf-8")
    exported = set(re.findall(r'"((?:tmi|kafka)_[a-z_]+)"', source))
    rules = (ROOT / "infra/monitoring/tmi-pipeline.rules.yml").read_text(encoding="utf-8")
    used = set(re.findall(r"\b(?:tmi|kafka)_[a-z_]+", rules))
    assert used and used <= exported

    dashboard = (ROOT / "infra/monitoring/tmi-pipeline.json").read_text(encoding="utf-8")
    shown = set(re.findall(r"\b(?:tmi_outbox|tmi_quarantine|kafka)_[a-z_]+", dashboard))
    assert shown and shown <= exported
