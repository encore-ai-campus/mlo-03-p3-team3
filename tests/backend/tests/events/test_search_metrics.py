"""읽기 전용 검색 관제의 표본, Kafka와 Spark 경로 및 실제 패널 쿼리를 시험한다."""

import json
import shutil
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import Mock

import pytest
from sqlalchemy import create_engine

from tmi_sns.modules.events.models import EventOutbox

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "data-pipelines/transforms"))
import search_metrics as metrics  # noqa: E402

DASHBOARD = json.loads((ROOT / "infra/monitoring/tmi-pipeline.json").read_text("utf-8"))
PANELS = {panel["id"]: panel for panel in DASHBOARD["panels"]}
NOW = datetime(2026, 11, 30, 3, 10, tzinfo=UTC)


def test_sample_does_not_fetch_payload_or_consider_post_views():
    engine = create_engine("sqlite://")
    EventOutbox.__table__.create(engine)
    with engine.begin() as db:
        for seq, kind, version in [(1, "created", 1), (2, "hidden", 2), (3, "viewed", 2)]:
            db.execute(
                EventOutbox.__table__.insert(),
                dict(
                    id=seq,
                    event_id=str(seq),
                    event_type=f"post.{kind}",
                    schema_version=version,
                    aggregate_type="post",
                    aggregate_id=9,
                    payload={"author_id": 314159},
                    occurred_at=NOW.replace(tzinfo=None),
                ),
            )
    assert metrics.sample(engine) == [(2, 9, NOW.replace(tzinfo=None))]
    engine.dispose()


def test_search_alias_fresh_old_missing_and_partial():
    client = Mock()
    assert metrics.index_values(client, [], NOW) == {"sample_events": 0}
    client.post.assert_not_called()
    events = [
        (1, 7, NOW - timedelta(minutes=4)),
        (2, 7, NOW - timedelta(minutes=2)),
        (3, 8, NOW - timedelta(minutes=1)),
    ]
    result = {
        "timed_out": False,
        "_shards": {"failed": 0},
        "hits": {"hits": [{"_id": "7", "_version": 1}]},
    }
    client.post.return_value.json.return_value = result
    assert metrics.index_values(client, events, NOW) == {
        "sample_events": 3,
        "pending_events": 2,
        "oldest_pending_seconds": 120,
    }
    assert client.post.call_args.args == ("_search",)
    assert client.post.call_args.kwargs["json"]["_source"] is False
    result["hits"]["hits"] = [{"_id": "7", "_version": 5}, {"_id": "8", "_version": 3}]
    assert metrics.index_values(client, events, NOW)["oldest_pending_seconds"] == 0
    result["_shards"]["failed"] = 1
    with pytest.raises(ValueError, match="부분 검색"):
        metrics.index_values(client, events, NOW)


def test_logstash_failure_counters_and_zero_are_distinct_from_missing(tmp_path):
    stats = {
        "pipelines": {
            "tmi-posts": {
                "queue": {"events_count": 0},
                "plugins": {
                    "outputs": [
                        {"id": "other", "documents": {"non_retryable_failures": 991}},
                        {
                            "id": "posts_output",
                            "documents": {"non_retryable_failures": 3},
                            "user_id": 314159,
                        },
                    ]
                },
            }
        }
    }
    path = tmp_path / "logstash.prom"
    metrics.publish(path, "logstash", metrics.logstash_values(stats), NOW)
    first = path.read_text()
    assert "queue_events 0.0" in first and "document_failures_total 3.0" in first
    assert "314159" not in first and "bulk_failures" not in first and "{" not in first
    metrics.publish(path, "logstash", {}, NOW)
    assert "queue_events" not in path.read_text()


def test_progress_is_opt_in_and_source_errors_do_not_stop_processing(tmp_path, monkeypatch):
    path = tmp_path / "usage.prom"
    monkeypatch.delenv("USAGE_METRICS_FILE", raising=False)
    progress = {
        "processedRowsPerSecond": 0,
        "sources": [{"metrics": {"maxOffsetsBehindLatest": "0"}}],
    }
    checkpoint = Mock(return_value=123)
    monkeypatch.setattr(metrics, "checkpoint_time", checkpoint)
    metrics.report_usage(None, "unused", progress, None, 0, NOW)
    checkpoint.assert_not_called()
    monkeypatch.setenv("USAGE_METRICS_FILE", str(path))
    metrics.report_usage(None, "test", progress, 321, 0, NOW)
    lines = path.read_text()
    assert "checkpoint_timestamp_seconds 123.0" in lines
    assert "processed_timestamp_seconds 321.0" in lines
    assert "rows_per_second 0.0" in lines and "lag_seconds 0.0" in lines
    checkpoint.side_effect = OSError("HDFS")
    metrics.report_usage(None, "test", {}, None, 0, NOW)
    assert path.read_text().strip().split()[0] == "tmi_search_spark_collected_timestamp_seconds"
    assert len(path.read_text().splitlines()) == 1
    monkeypatch.setenv("USAGE_METRICS_FILE", str(tmp_path / "absent" / "usage.prom"))
    metrics.report_usage(None, "test", progress, 321, 0, NOW)


def test_dashboard_matches_sources_and_links():
    assert len(PANELS) == len(DASHBOARD["panels"])
    assert DASHBOARD["uid"] == "tmi-pipeline"
    assert "tmi-es-posts" in PANELS[3]["targets"][0]["expr"]
    assert "tmi.activity.recorded.v1" in PANELS[4]["targets"][0]["expr"]
    occupied = set()
    for panel in PANELS.values():
        assert panel["links"][0]["url"].startswith("https://github.com/encore-ai-campus/")
        assert panel["datasource"]["uid"] == "${prometheus}"
        pos = panel["gridPos"]
        for x in range(pos["x"], pos["x"] + pos["w"]):
            for y in range(pos["y"], pos["y"] + pos["h"]):
                assert 0 <= x < 24 and (x, y) not in occupied
                occupied.add((x, y))
        for target in panel["targets"]:
            assert not any(
                token in target["expr"]
                for token in ("vector(0)", "user_id", "keyword_id", "query=", "member_id")
            )


@pytest.mark.skipif(not shutil.which("promtool"), reason="promtool이 설치된 환경에서 실행")
def test_actual_promql_distinguishes_index_and_stream_delay(tmp_path):
    def check(expr, expected=None, label=""):
        samples = [] if expected is None else [{"labels": label, "value": expected}]
        return {"expr": expr, "eval_time": "6m", "exp_samples": samples}

    tests = [
        {
            "name": "수집 전에는 전 패널이 비어 있음",
            "interval": "1m",
            "promql_expr_test": [
                check(target["expr"]) for panel in PANELS.values() for target in panel["targets"]
            ],
        }
    ]
    for name, index, spark, sampled in [
        ("색인만 밀림", 360, 0, 360),
        ("통계만 밀림", 0, 420, 360),
        ("두 경로 모두 정상", 0, 0, 360),
        ("만료된 관측", 0, 0, 180),
    ]:
        fresh = sampled == 360
        inputs = {
            "tmi_search_index_collected_timestamp_seconds": sampled,
            "tmi_search_spark_collected_timestamp_seconds": sampled,
            "tmi_search_index_oldest_pending_seconds": index,
            "tmi_search_spark_lag_seconds": spark,
        }
        tests.append(
            {
                "name": name,
                "interval": "1m",
                "input_series": [
                    {"series": key, "values": f"{value}x6"} for key, value in inputs.items()
                ],
                "promql_expr_test": [
                    check(
                        PANELS[9]["targets"][0]["expr"],
                        index if fresh else None,
                        "tmi_search_index_oldest_pending_seconds",
                    ),
                    check(
                        PANELS[7]["targets"][0]["expr"],
                        spark if fresh else None,
                        "tmi_search_spark_lag_seconds",
                    ),
                ],
            }
        )
    path = tmp_path / "dashboard.test.yml"
    path.write_text(json.dumps({"tests": tests}, ensure_ascii=False))
    subprocess.run(["promtool", "test", "rules", str(path)], check=True)


def test_search_http_counts_responses_without_logging_request_content(
    tmp_path, monkeypatch, capsys
):
    import logging

    from search_http_metrics import SearchResponses

    output = tmp_path / "search.prom"
    monkeypatch.setenv("SEARCH_HTTP_METRICS_FILE", str(output))
    handler = SearchResponses()
    try:
        for method, path, code in [
            ("GET", "/api/search?q=private&visit=secret", 200),
            ("GET", "/api/search", 503),
            ("GET", "/api/search", 500),
            ("GET", "/api/search", 429),
            ("GET", "/api/search", 422),
            ("GET", "/api/search/corrections", 500),
            ("POST", "/api/search", 500),
        ]:
            args = ("private", method, path, "1.1", code)
            handler.handle(logging.LogRecord("uvicorn.access", 20, "", 0, "%s", args, None))
        handler.snapshot()
        contents = output.read_text()
        assert "tmi_search_api_requests_total 3.0" in contents
        assert "tmi_search_api_failures_total 2.0" in contents
        assert "tmi_search_api_collected_timestamp_seconds" in contents
        assert not any(item in contents for item in ("private", "secret", "/api", "?"))
        assert capsys.readouterr() == ("", "")
    finally:
        handler.close()
    handler.worker.join(timeout=1)
    assert not handler.worker.is_alive()
