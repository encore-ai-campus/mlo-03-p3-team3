"""#449가 연결한 5분 안의 재검색만 한국 시간 하루·방향별로 센다."""

import sys
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from tmi_sns.modules.search.models import SearchReformulationDaily

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "data-pipelines/transforms"))
import search_reformulations_daily as job  # noqa: E402
from ad_mart import session  # noqa: E402

DAY = date(2026, 12, 28)
LAST = datetime(2026, 12, 28, 14, 59, 59, tzinfo=UTC)
SCHEMA = (
    "search_id STRING, user_id BIGINT, keyword_id BIGINT, "
    "requery_keyword_id BIGINT, searched_at TIMESTAMP"
)


@pytest.fixture(scope="module")
def spark():
    pytest.importorskip("pyspark")
    made = session("test-search-reformulations")
    made.sparkContext.setLogLevel("ERROR")
    yield made
    made.stop()


@pytest.fixture
def engine():
    db = create_engine("sqlite://")
    with db.begin() as c:
        c.execute(text("ATTACH DATABASE ':memory:' AS tmi"))
        c.execute(text("ATTACH DATABASE ':memory:' AS tmi_admin"))
        c.execute(text("CREATE TABLE tmi.search_keywords (id, normalized, review_status)"))
        c.execute(
            text("""
            INSERT INTO tmi.search_keywords VALUES
            (1,'커피','approved'), (2,'카페','approved'), (3,'차','pending'),
            (4,'제외','excluded'), (5,'거절','rejected'), (6,'안녕＠mail','approved'),
            (7,'１ (２) ３.４‐５–６７','approved'), (8,'#태그','approved')
        """)
        )
        c.execute(
            text("""
            CREATE TABLE tmi_admin.pipeline_runs
            (id INTEGER PRIMARY KEY, job, partition_dt, status, rows_written)
        """)
        )
        SearchReformulationDaily.__table__.create(c)
    yield db
    db.dispose()


def pair(start, end, people=5):
    return {"keyword_id": start, "requery_keyword_id": end, "unique_searchers": people}


def members(start, end, count=5):
    return [(f"{start}-{end}-{who}", who, start, end, LAST) for who in range(1, count + 1)]


def test_directions_unique_members_and_late_midnight_link(spark):
    # 자정 직전 검색의 다음 날 연결이 #449 재계산으로 들어오면 시작일 수치만 바뀐다.
    rows = members(1, 2, 4) + members(2, 1, 6) + members(2, 2) + members(1, None)
    rows += [
        rows[0],
        ("again", 1, 1, 2, LAST),
        ("", 5, 1, 2, LAST),
        ("guest", None, 1, 2, LAST),
        ("test", job.FAKE_IDS, 1, 2, LAST),
        ("tomorrow", 5, 1, 2, LAST + timedelta(seconds=1)),
        ("conflict", 5, 1, 2, LAST),
        ("conflict", 8, 1, 2, LAST),
    ]
    assert job.aggregate(spark.createDataFrame(rows, SCHEMA), DAY) == [pair(2, 1, 6)]
    rows.append(("late", 5, 1, 2, LAST))
    result = job.aggregate(spark.createDataFrame(rows, SCHEMA), DAY)
    assert sorted(result, key=lambda row: row["keyword_id"]) == [pair(1, 2), pair(2, 1, 6)]


def test_public_status_on_both_sides(engine):
    rows = [pair(1, i) for i in range(2, 10)] + [pair(i, 1) for i in range(2, 10)]
    with engine.connect() as db:
        assert job.public_pairs(db, rows) == [pair(1, 2), pair(2, 1)]
        db.execute(text("UPDATE tmi.search_keywords SET review_status='excluded' WHERE id=1"))
        assert job.public_pairs(db, rows) == []
        assert job.public_pairs(db, []) == []


def read_pairs(engine):
    with engine.connect() as c:
        return c.execute(
            text(
                "SELECT day, keyword_id, requery_keyword_id, unique_searchers "
                "FROM tmi_admin.search_reformulations_daily ORDER BY day, keyword_id"
            )
        ).all()


def test_transaction_rolls_back_on_insert_failure_and_invalid_data(engine):
    now = datetime(2026, 12, 29)
    assert job.save(engine, DAY, [pair(1, 2)], now) == 1
    before = read_pairs(engine)
    # 고유 키 충돌은 날짜 삭제와 첫 번째 삽입까지 되돌려야 한다.
    with pytest.raises(IntegrityError):
        job.save(engine, DAY, [pair(2, 1), pair(2, 1)], now)
    for data in (pair(1, 2, 4), pair(1, 1), pair(0, 2)):
        with pytest.raises(ValueError):
            job.save(engine, DAY, [data], now)
    assert read_pairs(engine) == before


def test_new_gold_after_insert_rolls_back_replacement(engine, monkeypatch):
    now = datetime(2026, 12, 29)
    job.save(engine, DAY, [pair(1, 2)], now)
    before = read_pairs(engine)
    add = text(
        "INSERT INTO tmi_admin.pipeline_runs (job, partition_dt, status, rows_written) "
        "VALUES ('search_daily', :day, 'success', 5)"
    )
    with engine.begin() as db:
        db.execute(add, {"day": DAY})
        source = job.latest(db, DAY)

    insert = job.insert

    def change(db, *args):
        insert(db, *args)
        # 최신 실행 번호만 바뀌고 상태와 건수는 동일한 경우도 교체를 중지한다.
        db.execute(add, {"day": DAY})

    monkeypatch.setattr(job, "insert", change)
    with pytest.raises(SystemExit, match="search_daily"):
        job.save(engine, DAY, [pair(2, 1)], now, source=source)
    assert read_pairs(engine) == before


def test_daily_publication_and_failed_replacement_keep_previous(engine, spark, tmp_path):
    from lake import Lake

    lake = Lake(spark, (tmp_path / "lake").as_uri())
    rows = members(1, 2) + members(2, 1, 4) + members(1, 3)
    lake.write(spark.createDataFrame(rows, SCHEMA), job.FACT, DAY)

    def run(name, status, n):
        with engine.begin() as c:
            c.execute(
                text("""
                INSERT INTO tmi_admin.pipeline_runs (job, partition_dt, status, rows_written)
                VALUES (:job, :day, :status, :n)
            """),
                dict(job=name, day=DAY, status=status, n=n),
            )

    tomorrow = DAY + timedelta(days=1)
    with pytest.raises(SystemExit, match="search_daily"):
        job.build(lake, engine, DAY)
    run("search_daily", "success", len(rows))
    run("search_quality_hourly", "success", len(rows))
    assert job.targets(engine, tomorrow, job=job.JOB) == [DAY]
    assert job.build(lake, engine, DAY) == 1
    initial = read_pairs(engine)
    assert initial == [(DAY.isoformat(), 1, 2, 5)]
    run(job.JOB, "success", 1)
    assert job.targets(engine, tomorrow, job=job.JOB) == []
    assert job.build(lake, engine, DAY) == 1
    assert read_pairs(engine) == initial

    for state in ("running", "failed", "success"):
        run("search_daily", state, 0)
        with pytest.raises(SystemExit, match="search_daily"):
            job.build(lake, engine, DAY)
        assert read_pairs(engine) == initial

    # 재계산 결과 자격을 잃은 쌍은 지운다. 다른 날짜에는 영향을 주지 않는다.
    run("search_daily", "success", len(rows))
    assert job.targets(engine, tomorrow, job=job.JOB) == [DAY]
    job.save(engine, tomorrow, [pair(2, 1)], datetime(2026, 12, 30))
    with engine.begin() as c:
        c.execute(text("UPDATE tmi.search_keywords SET review_status='excluded' WHERE id=2"))
    assert job.build(lake, engine, DAY) == 0
    assert read_pairs(engine) == [(tomorrow.isoformat(), 2, 1, 5)]


def test_search_gold_to_sns_five_minute_boundary(engine, spark, monkeypatch):
    """자정 직전 5명의 실제 #449 SQL에서 299초는 남고 300초는 빠진다."""
    import search_daily

    from tmi_sns.modules.search import reformulations

    records = []
    for start, change, seconds in ((1, 2, 299), (3, 4, 300)):
        for who in range(1, 6):
            uid = 10 * start + who
            records.append((f"s{uid}", uid, start, LAST, DAY))
            records.append(
                (f"e{uid}", uid, change, LAST + timedelta(seconds=seconds), DAY + timedelta(days=1))
            )
    spark.createDataFrame(
        records,
        "search_id STRING, user_id BIGINT, keyword_id BIGINT, searched_at TIMESTAMP, dt DATE",
    ).selectExpr(
        "*",
        "'all' AS search_scope",
        "0 AS result_count",
        "1 AS latency_ms",
        "true AS is_zero_result",
    ).createOrReplaceTempView("starts")
    for name, fields in {
        "virtual_members": "user_id BIGINT",
        "after_click": "search_id STRING, clicked_visible_ms BIGINT, is_reacted BOOLEAN",
        "search_refinements": (
            "search_id STRING, user_id BIGINT, keyword_id BIGINT, "
            "event_id STRING, occurred_at TIMESTAMP"
        ),
        "clicks": (
            "search_id STRING, event_id STRING, rank INT, object_type STRING, "
            "object_id BIGINT, occurred_at TIMESTAMP"
        ),
    }.items():
        spark.createDataFrame([], fields).createOrReplaceTempView(name)
    sql = search_daily.FACT_SQL.format(day=DAY, end="2026-12-29 15:00:00", current_list=True)
    rows = job.aggregate(spark.sql(sql), DAY)
    assert rows == [pair(1, 2)]
    job.save(engine, DAY, rows, datetime(2026, 12, 28, 15))
    monkeypatch.setattr(reformulations, "utcnow", lambda: datetime(2026, 12, 28, 15))
    with Session(engine) as db:
        assert reformulations.suggestions(db, "커피") == ["카페"]
        assert reformulations.suggestions(db, "카페") == []
