"""검색 한 번당 한 행. 실제 Silver 열과 날짜 폴더를 써서 Spark 배치를 검증한다."""

import json
import re
import sys
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "data-pipelines/transforms"))
import lake  # noqa: E402
import lake_daily  # noqa: E402
import search_daily as job  # noqa: E402
from ad_mart import session  # noqa: E402

DAY = date(2026, 12, 28)
NEXT = DAY + timedelta(days=1)
MIDNIGHT = datetime(2026, 12, 28, 15, tzinfo=UTC)


@pytest.fixture(scope="module")
def spark():
    pytest.importorskip("pyspark")
    made = session("test-search-daily")
    made.sparkContext.setLogLevel("ERROR")
    yield made
    made.stop()


@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    with engine.begin() as conn:
        conn.execute(text("ATTACH DATABASE ':memory:' AS tmi_admin"))
        conn.execute(
            text(
                "CREATE TABLE tmi_admin.pipeline_runs "
                "(id INTEGER PRIMARY KEY, job, partition_dt, is_backfill, status, "
                "rows_written, started_at, ended_at)"
            )
        )
        conn.execute(text("CREATE TABLE tmi_admin.search_hourly (bucket_start, searches)"))
        conn.execute(
            text(
                "CREATE TABLE tmi_admin.dq_checks "
                "(check_id PRIMARY KEY, dataset, rule, threshold, severity, affects_metrics)"
            )
        )
        conn.execute(
            text(
                "CREATE TABLE tmi_admin.dq_check_runs "
                "(check_id, partition_dt, status, observed, expected, run_at)"
            )
        )
    yield engine
    engine.dispose()


def test_quality_compares_the_korean_day(db):
    with db.begin() as conn:
        for at, n in (
            ("2026-12-27 15:00:00", 60),
            ("2026-12-28 14:00:00", 40),
            ("2026-12-28 15:00:00", 999),
        ):
            conn.execute(
                text("INSERT INTO tmi_admin.search_hourly VALUES (:at, :n)"), {"at": at, "n": n}
            )
    assert job.hourly_gap(db, DAY, 101) == 0.01
    assert lake_daily.passed("DQ-S13", job.hourly_gap(db, DAY, 101))
    assert not lake_daily.passed("DQ-S13", job.hourly_gap(db, DAY, 102))
    assert job.hourly_gap(db, NEXT + timedelta(days=1), 1) is None


def silver_run(db, day, status):
    with db.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO tmi_admin.pipeline_runs (job, partition_dt, status) "
                "VALUES ('lake_daily', :day, :status)"
            ),
            {"day": day, "status": status},
        )


def test_only_successful_silver_can_replace_searches(db):
    silver_run(db, DAY, "success")
    for status in (None, "running", "failed", "success", "failed"):
        if status:
            silver_run(db, NEXT, status)
        if status == "success":
            job.require_silver(db, [DAY, NEXT])
        else:
            with pytest.raises(SystemExit, match="lake_daily"):
                job.require_silver(db, [DAY, NEXT])


def save(store, day, events):
    """lake_daily의 실제 열 매핑을 통과시킨다. 재전송은 Gold에서도 확인하려고 남긴다."""
    from pyspark.sql import functions as F

    rows = []
    for n, (kind, seconds, values) in enumerate(events):
        at = (MIDNIGHT + timedelta(seconds=seconds)).isoformat()
        data = {
            "event_id": f"{day}-{n}",
            "occurred_at": at,
            "event_type": kind,
            "session_id": values.get("session", "same-tab"),
            "payload": values,
        }
        rows.append((json.dumps(data),))
    parsed = (
        store.spark.createDataFrame(rows, "value STRING")
        .select(F.from_json("value", lake.EVENT_SCHEMA).alias("e"))
        .select("e.*")
        .withColumnRenamed("payload", "p")
        .cache()
    )
    for name in job.SOURCES:
        if name == "events":
            frame = parsed.selectExpr("event_id", "session_id = 'simulation' AS is_simulated")
            store.write(frame, "clean/events", day)
            continue
        kinds, cols = lake.TABLES[name]
        frame = parsed.where(F.col("event_type").isin(*kinds)).selectExpr(*cols)
        if name == "search_clicks":
            frame = frame.unionByName(frame)
        store.write(frame, f"clean/{name}", day)
    parsed.unpersist()


def search(sid, second, keyword=1, user=3, results=8):
    return (
        "search.completed",
        second,
        dict(
            search_id=sid,
            keyword_id=keyword,
            user_id=user,
            scope="all",
            result_count=results,
            latency_ms=21,
        ),
    )


def click(sid, second, post=41, user=3, kind="post", rank=4):
    return (
        "search.result_clicked",
        second,
        dict(
            search_id=sid,
            user_id=user,
            object_type=kind,
            object_id=post,
            rank=rank,
        ),
    )


def test_searches_survive_many_to_many_joins_and_late_arrival(spark, tmp_path, db, monkeypatch):
    monkeypatch.setattr(job, "yesterday", lambda: DAY)
    store = lake.Lake(spark, tmp_path.as_uri())
    silver_run(db, DAY, "success")
    silver_run(db, NEXT, "success")
    store.write(spark.createDataFrame([(3,)], "user_id BIGINT"), job.VIRTUAL, DAY)
    key = {"user_id": 3, "keyword_id": 1, "search_id": "first"}
    save(
        store,
        DAY,
        [
            search("first", -10),
            ("search.refined", -9, key),
            ("search.refined", -8, key),
            ("search.refined", -7, key | {"user_id": 5}),
            search("zero", -7200, user=4, results=0),
            search("test", -50, user=9_000_000_001),
            (
                "search.completed",
                -2,
                dict(
                    search_id="fake",
                    session="simulation",
                    user_id=3,
                    keyword_id=2,
                    scope="all",
                    result_count=7,
                    latency_ms=2,
                ),
            ),
            search("guest", -180, user=None),
            search("other", -60, user=8),
            search("edge", -600, user=9),
            search("ignored", -90, user=10),
            search("newer", -12, user=11),
            search("a", -10, keyword=1, user=12),
            search("b", -10, keyword=2, user=12),
            search("c", -9, keyword=3, user=12),
            click("guest", -160, user=None, kind="tag"),
            click("other", -40, user=8),
            click("ignored", -80, user=10),
            click("ignored", -100, user=10),
            click("ignored", -79, user=3),
            click("newer", -10, user=11),
            ("like.added", -9, {"post_id": 41, "user_id": 11}),
        ],
    )

    def run():
        n = job.build(store, db, DAY)
        rows = store.read(job.FACT, [DAY]).collect()
        assert len(rows) == n == 10
        return {row.search_id: row.asDict() for row in rows}

    initial = run()
    monkeypatch.setattr(job, "yesterday", lambda: NEXT)
    with pytest.raises(SystemExit, match="lake_daily"):
        run()
    assert store.read(job.FACT, [DAY]).count() == 10
    assert initial["a"]["requery_keyword_id"] == initial["b"]["requery_keyword_id"] == 3
    assert not initial["first"]["is_final"]
    assert not initial["first"]["is_abandoned"]
    assert initial["zero"]["is_abandoned"] and initial["zero"]["is_final"]
    assert initial["zero"]["is_zero_result"] and initial["zero"]["click_count"] == 0
    assert initial["zero"]["is_virtual"] is False
    assert initial["newer"]["is_reacted"]
    assert initial["ignored"]["click_count"] == 1
    assert initial["guest"]["first_click_object_type"] == "tag"
    assert initial["guest"]["requery_keyword_id"] is None
    assert initial["guest"]["clicked_visible_ms"] is None

    # 자정 후 10분 안 클릭과 5분 안 재검색. 같은 이벤트 재전송은 한 번만 센다.
    save(
        store,
        NEXT,
        [
            click("first", 0, rank=3),
            click("first", 1, post=42),
            click("first", 590),
            click("edge", 0, user=9),
            search("cross", 3, user=11),
            click("cross", 4, user=11),
            click("newer", 5, user=11),
            ("like.added", 6, dict(user_id=11, post_id=41)),
            search("repeat", 30),
            search("change", 289, keyword=5),
            search("edge-next", 240, keyword=6, user=8),
            (
                "post.exposed",
                8,
                dict(post_id=41, user_id=3, visible_ms=6000, surface="post_detail"),
            ),
            (
                "post.exposed",
                9,
                dict(post_id=41, user_id=3, visible_ms=5000, surface="home_latest"),
            ),
            (
                "post.exposed",
                9,
                dict(
                    post_id=41, user_id=3, visible_ms=5000, surface="post_detail", session="other"
                ),
            ),
            ("comment.created", 1800, dict(post_id=42, author_id=3)),
            ("like.added", 3, dict(post_id=1, user_id=8)),
            ("like.added", 1760, dict(post_id=41, user_id=8)),
            ("like.removed", 5, dict(post_id=41, user_id=10)),
        ],
    )
    later = NEXT + timedelta(days=2)
    assert DAY in job.targets(store, later)
    after = run()
    assert DAY not in job.targets(store, later)
    first = after["first"]
    assert first["refinement_count"] == first["click_count"] == 2
    assert first["first_click_ms"] == 10000 and first["first_click_object_id"] == 41
    assert first["first_click_rank"] == 3 and first["clicked_visible_ms"] == 6000
    assert first["is_reacted"] and first["is_final"] and first["is_virtual"]
    assert first["dt"] == DAY and first["requery_keyword_id"] == 5
    assert not after["other"]["is_reacted"] and not after["ignored"]["is_reacted"]
    assert after["other"]["requery_keyword_id"] is None
    assert after["edge"]["click_count"] == 0 and after["edge"]["is_abandoned"]
    document = (ROOT / "docs/data/gold-dictionary.md").read_text(encoding="utf-8")
    section = document.split("### `mart.fact_search`")[1].split("\n#")[0]
    cols = [line.split("|")[1] for line in section.splitlines() if line.startswith("| `")]
    assert set(first) == {c for cell in cols for c in re.findall(r"`(\w+)`", cell)} | {
        "user_id",
        "is_virtual",
        "dt",
    }
    assert run() == after

    # 임시 폴더를 완성하지 못해도 기존 날짜는 읽을 수 있어야 한다.
    with monkeypatch.context() as patch:
        patch.setattr(store, "write", lambda *args: None)
        with pytest.raises(SystemExit, match="임시 검색 표"):
            job.publish(store, None, DAY)
        assert store.read(job.FACT, [DAY]).count() == 10

    # 같은 글의 반응이 자정 전후 두 검색에 중복 귀속되면 안 된다.
    job.build(store, db, NEXT)
    cross = store.read(job.FACT, [NEXT]).where("search_id = 'cross'").first()
    assert cross.click_count == 1 and not cross.is_reacted

    # 같은 날, 다음 날 실버, 이미 저장된 과거 파티션과의 중복을 모두 막는다.
    store.write(
        spark.createDataFrame([("past",)], "search_id STRING"), job.FACT, DAY - timedelta(days=20)
    )
    for bad in (
        [search("dup", -99), search("dup", -98)],
        [search("change", -98)],
        [search("past", -98)],
    ):
        save(store, DAY, bad)
        with pytest.raises(SystemExit, match="DQ-U08"):
            run()
        assert store.read(job.FACT, [DAY]).count() == 10


def test_daily_run_records_failed_recalculation_separately(db, monkeypatch):
    from types import SimpleNamespace

    def rebuild(store, engine, day):
        if day == DAY:
            raise SystemExit("DQ-U08")
        return 1

    monkeypatch.setenv("ANALYTICS_DATABASE_URL", "sqlite://")
    monkeypatch.setenv("LAKE_DIR", "file:///unused")
    monkeypatch.setattr(sys, "argv", ["search_daily.py"])
    monkeypatch.setattr(job, "create_engine", lambda url: db)
    monkeypatch.setattr(job, "session", lambda app: SimpleNamespace(stop=lambda: None))
    monkeypatch.setattr(
        job, "Lake", lambda spark, root: SimpleNamespace(prune=lambda table, day: None)
    )
    monkeypatch.setattr(job, "yesterday", lambda: NEXT)
    monkeypatch.setattr(job, "targets", lambda store, day: [DAY])
    monkeypatch.setattr(job, "build", rebuild)
    job.main()
    with db.connect() as conn:
        records = conn.execute(
            text(
                "SELECT partition_dt, status, rows_written FROM tmi_admin.pipeline_runs "
                "WHERE job='search_daily' ORDER BY partition_dt"
            )
        ).all()
    assert records == [(DAY.isoformat(), "failed", 0), (NEXT.isoformat(), "success", 1)]


def test_publish_failure_keeps_last_warning_until_recovery(db, monkeypatch):
    def latest():
        with db.connect() as c:
            return c.execute(
                text("SELECT check_id,status FROM tmi_admin.dq_check_runs ORDER BY rowid")
            ).all()

    def fail(*args):
        raise OSError("임시 폴더 교체 실패")

    clean = {"DQ-U08": 0, "DQ-C08": 0, "DQ-S13": 0}
    monkeypatch.setattr(job, "publish", fail)
    with pytest.raises(SystemExit, match="DQ-U08"):
        job.publish_checked(None, db, None, DAY, clean | {"DQ-U08": 1})
    with pytest.raises(SystemExit, match="DQ-C08"):
        job.publish_checked(None, db, None, DAY, clean | {"DQ-C08": 2})
    before = latest()
    assert before == [("DQ-U08", "fail"), ("DQ-C08", "fail")]
    with pytest.raises(OSError, match="임시 폴더"):
        job.publish_checked(None, db, None, DAY, clean)
    assert latest() == before

    observed = []
    monkeypatch.setattr(job, "publish", lambda *args: observed.append(latest()))
    job.publish_checked(None, db, None, DAY, clean | {"DQ-S13": 0.02})
    assert observed == [before]
    assert latest() == before + [("DQ-U08", "pass"), ("DQ-C08", "pass"), ("DQ-S13", "fail")]
