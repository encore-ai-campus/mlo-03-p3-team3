"""#468 검색 단계, 미측정과 재계산 안전성."""

import sys
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "data-pipelines/transforms"))
import search_conversion as flow  # noqa: E402
import search_daily as gold  # noqa: E402
from ad_mart import session  # noqa: E402
from lake import Lake  # noqa: E402

DAY = date(2026, 12, 30)
AT = datetime(2026, 12, 30, 14, 59, 50, tzinfo=UTC)


def test_search_conversion_same_post_and_window(tmp_path):
    pytest.importorskip("pyspark")
    spark = session("test-search-conversion")
    try:
        store = Lake(spark, tmp_path.as_uri())
        starts = spark.createDataFrame(
            [
                (str(i), i, AT, "all", i * 100, i >= 8, 2 if i == 0 else int(i < 4), True)
                for i in range(10)
            ],
            "search_id STRING, user_id BIGINT, searched_at TIMESTAMP, search_scope STRING, "
            "latency_ms INT, is_zero_result BOOLEAN, click_count LONG, is_final BOOLEAN",
        )
        starts.createOrReplaceTempView("starts")

        def event(i, post, secs, name, kind="post"):
            return (str(i), i, AT + timedelta(seconds=secs), name, kind, post, 1, "tab")

        raw = [
            event(0, 100, 10, "a"),
            event(0, 100, 10, "a"),
            event(0, 101, 11, "b"),
            event(1, 100, 2, "c"),
            event(2, 100, 2, "d", "tag"),
            event(3, 100, 2, "e", "user"),
            event(4, 100, 600, "f"),
        ]
        spark.createDataFrame(
            raw,
            "search_id STRING, user_id BIGINT, occurred_at TIMESTAMP, event_id STRING, "
            "object_type STRING, object_id BIGINT, rank INT, session_id STRING",
        ).createOrReplaceTempView("search_clicks")
        spark.sql(gold.CLICKS_SQL).createOrReplaceTempView("clicks")
        views = spark.createDataFrame(
            [
                ("v", 0, 101, AT + timedelta(seconds=12), "tab"),
                ("v2", 0, 101, AT + timedelta(seconds=13), "tab"),
                ("v3", 1, 100, AT + timedelta(seconds=4), "other"),
            ],
            "event_id STRING, user_id BIGINT, post_id BIGINT, occurred_at TIMESTAMP, "
            "session_id STRING",
        )
        store.write(views.limit(0), "clean/post_views", DAY)
        store.write(views, "clean/post_views", DAY + timedelta(days=1))
        spark.createDataFrame(
            [
                ("a1", 0, 100, AT + timedelta(seconds=20), "like", True),
                ("a2", 0, 101, AT + timedelta(seconds=1811), "like", True),
                ("a3", 0, 101, AT + timedelta(seconds=18), "bookmark", True),
                ("a4", 1, 100, AT + timedelta(seconds=18), "like", True),
            ],
            "event_id STRING, user_id BIGINT, post_id BIGINT, occurred_at TIMESTAMP, "
            "reaction_type STRING, is_added BOOLEAN",
        ).createOrReplaceTempView("reactions")
        comments = spark.createDataFrame(
            [("r", 0, 101, AT + timedelta(seconds=1810), "comment.created")],
            "event_id STRING, author_id BIGINT, post_id BIGINT, occurred_at TIMESTAMP, "
            "event_type STRING",
        )
        comments.limit(0).createOrReplaceTempView("comment_changes")
        days = [DAY, DAY + timedelta(days=1)]
        (before,) = flow.aggregate(store, starts, days)
        assert before["reactions"] == 0
        comments.createOrReplaceTempView("comment_changes")
        (row,) = flow.aggregate(store, starts, days)
        assert [row[k] for k in flow.COUNTS] == [10, 8, 4, 2, 1, 1, 10, 1, 2, 2, 5, 0]
        assert row["bucket"] == "2026-12-30 14:00:00"
        assert not row["pending"]
    finally:
        spark.stop()


def test_activity_metrics_isolated_and_final_searches_preserved(monkeypatch, capsys):
    db = create_engine("sqlite://")
    with db.begin() as conn:
        conn.exec_driver_sql("ATTACH DATABASE ':memory:' AS tmi_admin")
        conn.exec_driver_sql(
            "CREATE TABLE tmi_admin.activity_hourly "
            "(bucket_start, metric, dimension, value, is_provisional, computed_at, "
            "PRIMARY KEY(bucket_start,metric,dimension))"
        )
        conn.exec_driver_sql(
            "CREATE TABLE tmi_admin.pipeline_runs "
            "(id INTEGER PRIMARY KEY, job, partition_dt, is_backfill, status, "
            "rows_written, started_at, ended_at)"
        )
        conn.exec_driver_sql(
            "INSERT INTO tmi_admin.activity_hourly VALUES "
            "('2026-12-30 14:00:00','sessions','all',100,0,'now')"
        )
    group = dict(zip(flow.COUNTS, [10, 8, 4, 2, 1, 1, 10, 1, 2, 2, 5, 0], strict=True))
    group.update(bucket="2026-12-30 14:00:00", scope="all", pending=True)
    for state in [True, False, False]:
        assert flow.save(db, DAY, [group | {"pending": state}], 10) == 24 * 4 * len(flow.COUNTS)
    for invalid in ([group], [], [group | {"reactions": 10}]):
        with pytest.raises(ValueError):
            flow.save(db, DAY, invalid, 10 if invalid else 0)

    def fail(*args):
        raise RuntimeError("secret details")

    monkeypatch.setattr(flow, "aggregate", fail)
    flow.publish(None, db, None, [DAY], 10)
    assert "secret" not in capsys.readouterr().out
    with db.connect() as conn:
        assert conn.scalar(text("SELECT status FROM tmi_admin.pipeline_runs")) == "failed"
        assert (
            conn.scalar(text("SELECT value FROM tmi_admin.activity_hourly WHERE metric='sessions'"))
            == 100
        )
        assert (
            conn.scalar(
                text(
                    "SELECT SUM(value) FROM tmi_admin.activity_hourly "
                    "WHERE metric='search_flow_posts'"
                )
            )
            == 2
        )
    db.dispose()


def test_missing_partition_is_not_an_empty_view_history(monkeypatch):
    from types import SimpleNamespace

    tomorrow = DAY + timedelta(days=1)
    partitions = {DAY}
    store = SimpleNamespace(has=lambda table, day: table != "clean/post_views" or day in partitions)
    facts = SimpleNamespace(createOrReplaceTempView=lambda _: None)
    with pytest.raises(ValueError, match="열람"):
        flow.aggregate(store, facts, [DAY, tomorrow])

    # 기존 Gold를 유지하되 누락된 열람이 복구되면 재처리 대상으로 고른다.
    monkeypatch.setattr(gold, "days_between", lambda *_: [DAY])
    monkeypatch.setattr(
        gold,
        "saved_at",
        lambda _, table, day: 2 if (table, day) == ("clean/post_views", tomorrow) else 1,
    )
    assert gold.targets(store, tomorrow, changed_only=True) == []
    partitions.add(tomorrow)
    assert gold.targets(store, tomorrow, changed_only=True) == [DAY]
