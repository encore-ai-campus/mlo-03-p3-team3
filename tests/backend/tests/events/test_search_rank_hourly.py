"""순위의 분 단위 중복 제거와 품질의 검색별 원본을 구분한다."""

import json
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "data-pipelines/transforms"))
import search_rank_hourly as job  # noqa: E402
from ad_mart import session  # noqa: E402

AT = datetime(2026, 12, 28, 15)
HOUR = timedelta(hours=1)


@pytest.fixture(scope="module")
def spark():
    pytest.importorskip("pyspark")
    created = session("search-rank-test")
    created.sparkContext.setLogLevel("ERROR")
    yield created
    created.stop()


def fact(number, second, who=1, term=71, scope="posts"):
    return (str(number), (AT + timedelta(seconds=second)).replace(tzinfo=UTC), who, term, scope)


def test_minute_buckets_and_scope_do_not_change_quality_input(spark):
    records = [
        fact(1, 15),
        fact(1, 15),
        fact(2, 59, scope="tags"),
        fact(3, 60, scope="all"),
        fact(4, 20, who=2),
        fact(5, 20, who=2, term=73),
        fact(6, 20, scope="users"),
        fact(7, 20, who=None),
        fact(8, 20, who=9_000_000_000),
        fact(9, -1),
        fact(10, 3600),
    ]
    frame = spark.createDataFrame(
        records,
        "search_id STRING, searched_at TIMESTAMP, user_id BIGINT, keyword_id BIGINT, "
        "search_scope STRING",
    )
    totals = job.aggregate(frame, AT, AT + HOUR)
    assert sorted((r["keyword_id"], r["searches"], r["unique_searchers"]) for r in totals) == [
        (71, 3, 2),
        (73, 1, 1),
    ]
    assert all(r["bucket_start"] == AT for r in totals)
    assert frame.dropDuplicates(["search_id"]).count() == len(records) - 1


def test_kafka_counts_only_completions_and_uses_kst_boundary(spark):
    def record(kind, key, sec):
        at = (AT + timedelta(seconds=sec)).replace(tzinfo=UTC)
        return (
            json.dumps(
                dict(
                    event_type=kind,
                    schema_version=1,
                    event_id=f"e{key}",
                    occurred_at=at.isoformat(),
                    payload=dict(search_id=f"s{key}", keyword_id=71, scope="posts", user_id=1),
                )
            ),
        )

    events = [
        record("search.completed", 1, 0),
        record("search.completed", 1, 0),
        record("search.refined", 2, 60),
        record("search.served", 3, 120),
        record("search.completed", 4, 3599),
    ]
    messages = spark.createDataFrame(events, "value STRING")
    totals = job.aggregate(job.kafka_searches(messages), AT, AT + HOUR)
    assert totals == [dict(bucket_start=AT, keyword_id=71, searches=2, unique_searchers=1)]


@pytest.fixture
def rank_engine():
    from tmi_admin.modules.analytics.models import SearchRankHourly

    engine = create_engine("sqlite://")
    with engine.begin() as db:
        db.execute(text("ATTACH ':memory:' AS tmi_admin"))
        SearchRankHourly.__table__.create(db)
    yield engine
    engine.dispose()


def stored(engine):
    with engine.connect() as db:
        return db.execute(
            text(
                "SELECT bucket_start, keyword_id, searches, unique_searchers, is_provisional "
                "FROM tmi_admin.search_rank_hourly ORDER BY bucket_start,keyword_id"
            )
        ).all()


def test_reprocessing_and_finalization_are_atomic(rank_engine, monkeypatch):
    rows = [dict(bucket_start=AT, keyword_id=71, searches=15, unique_searchers=7)]
    assert job.save(rank_engine, [AT - HOUR, AT], rows, AT + HOUR, provisional=True) == 1
    before = stored(rank_engine)
    assert [r[1:] for r in before] == [(0, 0, 0, 1), (0, 0, 0, 1), (71, 15, 7, 1)]
    assert job.save(rank_engine, [AT], [], AT, provisional=True) == 0
    assert stored(rank_engine) == before
    assert job.save(rank_engine, [AT], rows, AT + 2 * HOUR, provisional=True) == 1
    assert stored(rank_engine) == before
    assert job.save(rank_engine, [AT], [], AT + 25 * HOUR, provisional=False) == 0
    confirmed = stored(rank_engine)
    assert [r[1:] for r in confirmed] == [(0, 0, 0, 1), (0, 0, 0, 0)]
    assert job.save(rank_engine, [AT], rows, AT + 26 * HOUR, provisional=True) == 0
    assert stored(rank_engine) == confirmed

    def fail(*args, **kwargs):
        raise OSError()

    monkeypatch.setattr(job, "insert", fail)
    with pytest.raises(OSError):
        job.save(rank_engine, [AT], rows, AT + 27 * HOUR, provisional=False)
    assert stored(rank_engine) == confirmed


def test_invalid_counts_or_hours_never_replace_data(rank_engine):
    row = dict(bucket_start=AT, keyword_id=71, searches=15, unique_searchers=7)
    job.save(rank_engine, [AT], [row], AT + HOUR, provisional=False)
    confirmed = stored(rank_engine)
    with pytest.raises(ValueError):
        job.save(rank_engine, [AT + timedelta(seconds=1)], [], AT + 2 * HOUR, provisional=False)
    for rows in [
        [row, row],
        [row | {"keyword_id": 0}],
        [row | {"searches": 3}],
        [row | {"bucket_start": AT + HOUR}],
    ]:
        with pytest.raises(ValueError):
            job.save(rank_engine, [AT], rows, AT + 2 * HOUR, provisional=False)
    assert stored(rank_engine) == confirmed


def test_known_hours_only_with_source_activity(spark):
    events = [
        (
            json.dumps(
                dict(
                    event_type="post.viewed",
                    event_id="ok",
                    occurred_at=AT.replace(tzinfo=UTC).isoformat(),
                )
            ),
        ),
        ("broken",),
    ]
    messages = spark.createDataFrame(events, "value STRING")
    assert job.coverage(messages, AT - HOUR, AT + HOUR * 2) == [AT]
    assert job.coverage(messages, AT + HOUR, AT + HOUR * 2) == []


def test_gold_rows_required_before_full_day_replacement(tmp_path, spark, rank_engine):
    from lake import Lake
    from search_daily import FACT

    engine = rank_engine
    day = (AT + job.KST).date()
    lake = Lake(spark, str(tmp_path / "lake"))
    with engine.begin() as db:
        db.execute(
            text("CREATE TABLE tmi_admin.pipeline_runs (id,job,partition_dt,status,rows_written)")
        )
        db.execute(
            text("INSERT INTO tmi_admin.pipeline_runs VALUES(1,'search_daily',:day,'success',3)"),
            {"day": day.isoformat()},
        )
    with pytest.raises(SystemExit, match="완료"):
        job.finalize(lake, engine, day)
    frame = spark.createDataFrame(
        [fact(1, 0), fact(2, 10), fact(3, 60)],
        "search_id STRING, searched_at TIMESTAMP, user_id BIGINT, "
        "keyword_id BIGINT, search_scope STRING",
    )
    lake.write(frame, FACT, day)
    assert job.finalize(lake, engine, day) == 1
    saved = stored(engine)
    assert len(saved) == 25 and saved[1][1:] == (71, 2, 1, 0)
    assert len([r for r in saved if r.keyword_id == 0 and not r.is_provisional]) == 24
    with engine.begin() as db:
        db.execute(text("UPDATE tmi_admin.pipeline_runs SET rows_written=4"))
    with pytest.raises(SystemExit, match="건수"):
        job.finalize(lake, engine, day)
    assert stored(engine) == saved


def test_admin_read_matches_saved_bucket_at_exact_start(rank_engine):
    from sqlalchemy.orm import Session

    from tmi_admin.modules.analytics.search_rank_source import read

    with rank_engine.begin() as db:
        db.execute(text("CREATE TABLE search_keywords(id,normalized,review_status)"))
        db.execute(text("INSERT INTO search_keywords VALUES(71,'승인','approved')"))
    rows = [dict(bucket_start=AT, keyword_id=71, searches=15, unique_searchers=7)]
    job.save(rank_engine, [AT], rows, AT + HOUR, provisional=False)
    with Session(rank_engine) as db:
        assert read(db, AT - HOUR, AT) == []
        marker, row = read(db, AT, AT + HOUR)
        assert marker["keyword_id"] == 0 and row["word"] == "승인" and row["searches"] == 15


@pytest.mark.parametrize("changed", ["run", "status", "rows"])
def test_gold_change_during_save_is_rolled_back(rank_engine, monkeypatch, changed):
    day = (AT + job.KST).date()
    row = dict(bucket_start=AT, keyword_id=71, searches=15, unique_searchers=7)
    job.save(rank_engine, [AT], [row], AT + HOUR, provisional=False)
    before = stored(rank_engine)
    with rank_engine.begin() as db:
        db.execute(
            text("CREATE TABLE tmi_admin.pipeline_runs (id,job,partition_dt,status,rows_written)")
        )
        db.execute(
            text("INSERT INTO tmi_admin.pipeline_runs VALUES(1,'search_daily',:day,'success',3)"),
            {"day": day.isoformat()},
        )
        original = job.latest(db, day)
    write = job.insert

    def changed_before_commit(db, *args):
        write(db, *args)
        if changed == "run":
            db.execute(
                text(
                    "INSERT INTO tmi_admin.pipeline_runs VALUES(2,'search_daily',:day,'success',3)"
                ),
                {"day": day.isoformat()},
            )
        elif changed == "status":
            db.execute(text("UPDATE tmi_admin.pipeline_runs SET status='failed'"))
        else:
            db.execute(text("UPDATE tmi_admin.pipeline_runs SET rows_written=4"))

    monkeypatch.setattr(job, "insert", changed_before_commit)
    with pytest.raises(SystemExit, match="search_daily"):
        job.save(rank_engine, [AT], [], AT + HOUR * 2, provisional=False, source=original)
    assert stored(rank_engine) == before


def test_slow_kafka_read_does_not_replace_newer_provisional_result(rank_engine, monkeypatch):
    from unittest.mock import MagicMock

    clock = AT + HOUR
    spark = MagicMock()
    monkeypatch.setenv("KAFKA_BOOTSTRAP_SERVERS", "unused")
    monkeypatch.setattr(job, "utcnow", lambda: clock)
    monkeypatch.setattr(job, "coverage", lambda *args: [AT])
    monkeypatch.setattr(job, "kafka_searches", lambda frame: frame)

    def aggregate_during_newer_run(*args):
        nonlocal clock
        clock = AT + 3 * HOUR
        row = dict(bucket_start=AT, keyword_id=71, searches=15, unique_searchers=7)
        job.save(rank_engine, [AT], [row], AT + 2 * HOUR, provisional=True)
        return []

    monkeypatch.setattr(job, "aggregate", aggregate_during_newer_run)
    job.recent(rank_engine, spark, AT, AT + HOUR)
    assert [row[1:] for row in stored(rank_engine)] == [(0, 0, 0, 1), (71, 15, 7, 1)]
