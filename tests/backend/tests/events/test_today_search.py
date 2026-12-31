"""낮의 잠정 집계가 확정 폴더와 이력을 건드리지 않고, 새벽 확정값도 바꾸지 않는지 확인한다."""

import json
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from unittest.mock import MagicMock

import pytest
import search_daily
import search_quality_hourly as quality
import today_search as job
from daily import recorded
from lake import CLEAN, RAW, Lake
from lake_daily import judged, refine
from sqlalchemy import text

from tests.batch import make

DAY = date(2027, 1, 2)
BEFORE, AFTER = DAY - timedelta(days=1), DAY + timedelta(days=1)
MIDNIGHT = datetime(2027, 1, 1, 15, tzinfo=UTC)  # 한국 시간 1월 2일 0시
NOON = datetime(2027, 1, 2, 3, 20)  # 한국 시간 1월 2일 12시 20분
TABLES = ("pipeline_runs", "dq_check_runs", "search_quality_hourly", "activity_hourly")


@pytest.fixture
def db(split_db):
    engine = split_db("tmi", "tmi_admin")
    with engine.begin() as conn:
        make(conn, "tmi.search_keywords", "id INTEGER PRIMARY KEY")
        conn.execute(text("INSERT INTO tmi.search_keywords VALUES (7),(8)"))
        make(conn, "tmi_admin.search_hourly", "bucket_start, searches")
        make(conn, "tmi_admin.dq_checks", key="check_id")
        for table in TABLES:
            make(conn, f"tmi_admin.{table}")
    return engine


def event(kind, minute, name, **payload):
    """한국 시간 1월 2일 0시에서 minute분 지난 때의 기록."""
    at = MIDNIGHT + timedelta(minutes=minute)
    return at, {
        "event_id": name,
        "event_type": kind,
        "schema_version": 1,
        "event_seq": 1,
        "occurred_at": at.isoformat(),
        "received_at": at.isoformat(),
        "session_id": "tab",
        "device": "desktop",
        "aggregate_type": "search",
        "aggregate_id": 1,
        "payload": payload,
    }


def search(minute, sid, keyword=7, results=3):
    values = dict(user_id=3, search_id=sid, keyword_id=keyword, scope="all", latency_ms=20)
    return event("search.completed", minute, sid, result_count=results, **values)


def click(minute, sid):
    values = dict(user_id=3, search_id=sid, scope="all", sort="top", rank=1)
    return event(
        "search.result_clicked", minute, f"click-{sid}", object_type="post", object_id=41, **values
    )


EVENTS = [
    search(-1500, "older"),
    search(-2, "late-night"),
    click(3, "late-night"),
    search(60, "one"),
    click(61, "one"),
    search(65, "none", results=0),
    search(65, "none", results=0),  # 다시 보낸 기록
    search(700, "eleven", keyword=8),  # 11시 40분
    search(730, "now"),  # 12시 10분. 아직 끝나지 않은 시간이다.
    search(1000, "evening"),
    click(1001, "evening"),
    search(1439, "last"),
    click(1441, "last"),
]


def messages(spark, day, until):
    """그날 Kafka가 until까지 받은 것."""
    start = MIDNIGHT + timedelta(days=(day - DAY).days)
    rows = [
        ("tmi.activity.recorded.v1", 0, n, at, None, json.dumps(body), at, body["event_type"])
        for n, (at, body) in enumerate(EVENTS)
        if start <= at < min(start + timedelta(days=1), until.replace(tzinfo=UTC))
    ]
    return spark.createDataFrame(
        rows,
        "topic STRING, partition INT, offset BIGINT, kafka_timestamp TIMESTAMP, "
        "message_key STRING, value_text STRING, ingested_at TIMESTAMP, event_type STRING",
    )


def silver(lake, engine, day):
    """lake_daily가 그날을 정리한 결과와 성공 기록."""
    end = datetime(2027, 1, 9)
    lake.write(messages(lake.spark, day, end), RAW, day, "event_type")
    raw = [past for n in range(-2, 2) if lake.has(RAW, past := DAY + timedelta(days=n))]
    refine(lake, judged(lake.read(RAW, raw), raw[-1]), [day], [day])
    with recorded(engine, "lake_daily", day):
        pass


def dawn(lake, engine, day, monkeypatch):
    """day를 확정하는 새벽. 다음 날 행동이 새로 들어온 그 전날도 다시 계산한다."""
    monkeypatch.setattr(search_daily, "yesterday", lambda: day)
    silver(lake, engine, day)
    for past in (day, day - timedelta(days=1)):
        for name, work in (("search_daily", search_daily.build), (quality.JOB, quality.build)):
            with recorded(engine, name, past) as run:
                run["rows"] = work(lake, engine, past)


def table(engine, name, drop=()):
    with engine.connect() as conn:
        rows = conn.execute(text(f"SELECT * FROM tmi_admin.{name}")).mappings().all()
    return sorted(
        json.dumps({k: v for k, v in row.items() if k not in drop}, default=str) for row in rows
    )


def results(lake, engine):
    """시각과 번호를 뺀 모든 결과."""
    drop = ("id", "computed_at", "started_at", "ended_at", "run_at")
    found = {name: table(engine, name, drop) for name in TABLES}
    found["pipeline_runs"] = [row for row in found["pipeline_runs"] if job.JOB not in row]
    facts = lake.read(search_daily.FACT, [BEFORE, DAY, AFTER]).toJSON().collect()
    return found | {"facts": sorted(facts)}


def files(root: Path):
    return {str(p): p.stat().st_mtime_ns for p in root.rglob("*") if p.is_file()}


def until_yesterday(spark, root, engine, monkeypatch):
    lake = Lake(spark, root.as_uri())
    silver(lake, engine, BEFORE - timedelta(days=1))
    dawn(lake, engine, BEFORE, monkeypatch)
    return lake


@pytest.fixture
def daytime(spark, tmp_path, db, monkeypatch):
    """오늘 낮. 어제까지는 확정했다."""
    monkeypatch.setattr(job, "yesterday", lambda: BEFORE)
    monkeypatch.setattr(job, "received", lambda spark, day: messages(spark, day, NOON))
    lake = until_yesterday(spark, tmp_path / "lake", db, monkeypatch)
    return lake, job.Today(lake, (tmp_path / "today").as_uri(), DAY)


@pytest.mark.parametrize(
    "lake, root, allowed",
    [
        ("hdfs:///", "hdfs:///user/tmi-spark/today", True),
        ("hdfs:///", "hdfs:///", False),
        ("hdfs:///", "hdfs:///user/tmi-spark", False),
        ("hdfs:///", "hdfs:///user/today/..", False),
        ("hdfs:///", "", False),
        ("hdfs:///data/today", "hdfs:///data/today/", False),
        ("hdfs:///today/lake", "hdfs:///today", False),
    ],
)
def test_only_the_daytime_folder_can_be_cleared(monkeypatch, lake, root, allowed):
    monkeypatch.setattr(Lake, "__init__", lambda self, _, at: setattr(self, "root", at.rstrip("/")))
    today = object.__new__(job.Today)
    today.root, today.past = root.rstrip("/"), Lake(None, lake)
    today.fs, today.hadoop = MagicMock(), MagicMock()
    if allowed:
        today.clear()
        today.hadoop.Path.assert_called_once_with(root)
        return
    with pytest.raises(SystemExit, match="TODAY_DIR"):
        today.clear()
    today.fs.delete.assert_not_called()


def shown(engine):
    with engine.connect() as conn:
        return conn.execute(
            text(
                "SELECT bucket_start, keyword_id, searches, zero_results, clicks, is_provisional "
                "FROM tmi_admin.search_quality_hourly "
                "WHERE bucket_start >= '2027-01-01 15' ORDER BY bucket_start"
            )
        ).all()


def test_only_finished_hours_of_today_are_shown_as_provisional(daytime, tmp_path, db, monkeypatch):
    lake, today = daytime
    before = files(tmp_path / "lake"), table(db, "pipeline_runs"), table(db, "dq_check_runs")
    settled = [row for row in table(db, quality.JOB) if '"is_provisional": 0' in row]
    assert len(settled) == 1  # 그제 검색. 어제 늦은 밤 검색은 다음 새벽에 확정된다.
    earlier = table(db, quality.JOB)
    left = tmp_path / "today/clean/searches/dt=2027-01-01/failed-run"  # 멈춘 회차가 남긴 파일
    left.parent.mkdir(parents=True)
    left.write_text("x")
    for _ in range(2):  # 같은 범위를 다시 계산해도 같다.
        assert job.build(today, db, DAY, NOON) == 2
        assert [(str(at)[:13], *rest) for at, *rest in shown(db)] == [
            ("2027-01-01 16", 7, 2, 1, 1, 1),
            ("2027-01-02 02", 8, 1, 0, 0, 1),
        ]
    after = files(tmp_path / "lake"), table(db, "pipeline_runs"), table(db, "dq_check_runs")
    assert after == before
    assert not left.exists()
    assert set(earlier) <= set(table(db, quality.JOB))  # 어제까지의 행은 그대로다.
    assert not lake.has(f"{CLEAN}/searches", DAY)  # 확정만 읽는 배치에는 보이지 않는다.
    assert today.read(f"{CLEAN}/searches", [BEFORE, DAY]).count() == 5  # 어제 1건, 오늘 4건
    with pytest.raises(ValueError, match="오늘이 아닌"):
        today.write(None, f"{CLEAN}/searches", BEFORE)
    # 계산하다가 자정을 넘기면 저장하지 않는다.
    shown_before = shown(db)
    monkeypatch.setattr(job, "yesterday", lambda: DAY)
    with pytest.raises(SystemExit, match="끝나"):
        job.build(today, db, DAY, NOON)
    assert shown(db) == shown_before


def test_final_values_are_the_same_with_or_without_daytime_runs(
    spark, tmp_path, daytime, db, monkeypatch
):
    lake, today = daytime

    def finish(store):
        dawn(store, db, DAY, monkeypatch)
        dawn(store, db, AFTER, monkeypatch)
        return results(store, db)

    job.build(today, db, DAY, NOON)
    for step in ("aggregate", "insert"):  # 저장하기 전과 저장하는 도중에 실패한다.
        with monkeypatch.context() as patch:
            patch.setattr(quality, step, MagicMock(side_effect=RuntimeError))
            with pytest.raises(RuntimeError), recorded(db, job.JOB, DAY):
                job.build(today, db, DAY, NOON)
    assert len(shown(db)) == 2
    with_daytime = finish(lake)

    with db.begin() as conn:
        for name in TABLES:
            conn.execute(text(f"DELETE FROM tmi_admin.{name}"))
    plain = until_yesterday(spark, tmp_path / "plain", db, monkeypatch)
    assert finish(plain) == with_daytime
    assert [row.is_provisional for row in shown(db)] == [0] * len(shown(db))
