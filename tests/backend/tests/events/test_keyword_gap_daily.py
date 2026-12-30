"""검색별 Gold, 날짜별 글 사본, 트렌드를 붙여 소수 표본·재처리를 확인한다."""

import json
import sys
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from tmi_admin.modules.trends import service

sys.path.insert(0, str(Path(__file__).resolve().parents[4] / "data-pipelines/transforms"))
import keyword_gap_daily as job  # noqa: E402

DAY = date(2026, 12, 28)
START = datetime(2026, 12, 27, 15, tzinfo=UTC)


@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    with engine.begin() as db:
        for name in ("tmi", "tmi_admin"):
            db.execute(text(f"ATTACH DATABASE ':memory:' AS {name}"))
        db.execute(
            text(
                "CREATE TABLE tmi_admin.pipeline_runs "
                "(id INTEGER PRIMARY KEY, job, partition_dt, status, rows_written)"
            )
        )
        db.execute(text("CREATE TABLE tmi.search_keywords (id, normalized, review_status)"))
        db.execute(
            text(
                "CREATE TABLE tmi_admin.trend_keywords_hourly "
                "(term, bucket_start, source, doc_count, unique_authors, "
                "growth_rate, is_provisional)"
            )
        )
        db.execute(
            text(
                "CREATE TABLE tmi_admin.trend_topics (id INTEGER PRIMARY KEY, period_start, "
                "period, "
                "label, keywords, score NUMERIC, search_to_post_ratio NUMERIC, "
                "computed_at, review_status DEFAULT "
                "'pending', reviewed_by, reviewed_at)"
            )
        )
        for key, term in enumerate(
            ["없음", "일부", "공개", "제외", "소수", "010(1234)5678", "대기"], 1
        ):
            db.execute(
                text("INSERT INTO tmi.search_keywords VALUES (:id, :term, :status)"),
                {
                    "id": key,
                    "term": term,
                    "status": {4: "excluded", 7: "pending"}.get(key, "approved"),
                },
            )
            db.execute(
                text(
                    "INSERT INTO tmi_admin.trend_keywords_hourly VALUES "
                    "(:term, :at, 'search', 10, 5, 0.25, 0)"
                ),
                {"term": term, "at": START.replace(tzinfo=None)},
            )
    yield engine
    engine.dispose()


def record_run(db, name, count, status="success", day=DAY):
    with db.begin() as c:
        c.execute(
            text(
                "INSERT INTO tmi_admin.pipeline_runs (job,partition_dt,status,rows_written) "
                "VALUES (:name,:day,:status,:count)"
            ),
            dict(name=name, day=day, status=status, count=count),
        )


def test_missing_or_unsuccessful_inputs_keep_previous_candidates(db):
    record_run(db, "search_daily", 5)
    record_run(db, "trend_daily", 1, day=DAY - timedelta(days=1))
    for name in ("trend_daily", "search_daily"):
        for state in ("failed", "running"):
            record_run(db, name, 0, state)
            with pytest.raises(SystemExit, match=name):
                job.require_inputs(db, DAY)
        record_run(db, name, 5)
    assert job.require_inputs(db, DAY) == 5
    with db.begin() as c:
        c.execute(text("DELETE FROM tmi_admin.trend_keywords_hourly"))
    with pytest.raises(SystemExit, match="trend_daily"):
        job.require_inputs(db, DAY)
    record_run(db, "trend_daily", 0)
    assert job.require_inputs(db, DAY) == 5


def test_replay_keeps_review_and_ignores_other_sources(db):
    row = dict(
        keyword_id=1,
        term="없음",
        search_count=10,
        post_count=0,
        score=10,
        search_to_post_ratio=None,
        content_state="empty",
        growth_rate=None,
        zero_rate=1,
    )
    job.save(db, DAY, [row])
    with db.begin() as conn:
        conn.execute(text("UPDATE tmi_admin.trend_topics SET review_status='held', reviewed_by=7"))
        conn.execute(
            text(
                "INSERT INTO tmi_admin.trend_topics (period_start, period, label, keywords)"
                " VALUES (:day, 'day', '기타', '[]')"
            ),
            {"day": DAY},
        )
    job.save(db, DAY, [row | {"search_count": 12}])
    with db.connect() as conn:
        records = conn.execute(text("SELECT * FROM tmi_admin.trend_topics ORDER BY id")).all()
        assert len(records) == 2 and records[1].label == "기타"
        assert records[0].id == 1 and records[0].review_status == "held"
        assert records[0].reviewed_by == 7 and json.loads(records[0].keywords)["search_count"] == 12
    job.save(db, DAY, [])
    with db.connect() as conn:
        record = conn.execute(text("SELECT * FROM tmi_admin.trend_topics WHERE id = 1")).one()
        assert record.review_status == "held" and record.label == ""
        assert json.loads(record.keywords) == {"source": job.JOB, "keyword_id": 1, "active": 0}
    job.save(db, DAY, [row])
    with db.connect() as conn:
        assert (
            conn.scalar(text("SELECT review_status FROM tmi_admin.trend_topics WHERE id=1"))
            == "held"
        )


def previous_day(db, people, count=20, provisional=False):
    with db.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO tmi_admin.trend_keywords_hourly VALUES "
                "('공개', :at, 'search', :count, :people, NULL, :provisional)"
            ),
            dict(
                at=(START - timedelta(days=1)).replace(tzinfo=None),
                count=count,
                people=people,
                provisional=provisional,
            ),
        )


@pytest.mark.parametrize(
    "people, count, provisional, expected",
    [
        (1, 20, False, None),
        (4, 20, False, None),
        (5, 20, False, -0.5),
        (None, 20, False, None),
        (5, 9, False, None),
        (5, 10, False, 0),
        (5, 20, True, None),
    ],
)
def test_growth_rechecks_previous_day_instead_of_copying_legacy_rate(
    db, people, count, provisional, expected
):
    previous_day(db, people, count, provisional)
    growth = {word: rate for _, word, _, rate in job.trends(db, DAY)}
    assert growth["공개"] == expected
    assert growth["없음"] is None  # 전일 행이 없어도 오늘의 후보는 유지한다.


@pytest.fixture(scope="module")
def spark():
    pytest.importorskip("pyspark")
    made = job.session("test-keyword-gap-daily")
    made.sparkContext.setLogLevel("ERROR")
    yield made
    made.stop()


def test_thresholds_snapshots_and_gold_replay(spark, db, tmp_path, monkeypatch):
    previous_day(db, 5)
    lake = job.Lake(spark, str(tmp_path))
    with pytest.raises(SystemExit, match="search_daily"):
        job.compute(lake, db, DAY)
    searches = [
        (key, user, START + timedelta(minutes=minute), user == 1)
        for key in range(1, 8)
        for minute in range(2)
        for user in range(1, 6)
        if not (key == 5 and user == 5)
    ]
    searches.extend([(5, 5, START + timedelta(days=1), True), (5, None, START, True)])
    lake.write(
        spark.createDataFrame(
            searches,
            "keyword_id BIGINT, user_id BIGINT, searched_at TIMESTAMP, is_zero_result BOOLEAN",
        ),
        job.FACT,
        DAY,
    )
    record_run(db, "search_daily", len(searches))
    with pytest.raises(SystemExit, match="trend_daily"):
        job.build(lake, db, DAY)
    record_run(db, "trend_daily", 7)
    missing = job.compute(lake, db, DAY).collect()
    assert {r.keyword_id for r in missing} == {1, 2, 3}
    assert all(
        r.content_state == "missing" and r.post_count is None and r.score is None for r in missing
    )
    posts = [(i, i, "active", START, None) for i in range(1, 6)]
    posts += [
        (6, 6, "hidden", START, None),
        (7, 7, "active", START, START),
        (8, 8, "active", START - timedelta(seconds=1), None),
    ]
    lake.write(
        spark.createDataFrame(
            posts,
            "post_id BIGINT, author_id BIGINT, post_status STRING, post_created_at TIMESTAMP, "
            "post_deleted_at TIMESTAMP",
        ),
        job.POSTS,
        DAY,
    )
    tags = [(i, "일부") for i in range(1, 5)] + [(i, "공개") for i in range(1, 6)]
    tags += [(i, "없음") for i in range(6, 9)] + [(5, "공개")]
    lake.write(spark.createDataFrame(tags, "post_id BIGINT, tag_name STRING"), job.HASHTAGS, DAY)
    for _ in range(2):
        assert job.build(lake, db, DAY) == 3
    gold = lake.read(job.TABLE, [DAY])
    assert not {"term", "user_id", "author_id", "members", "authors", "n"} & set(gold.columns)
    empty, protected, available = gold.orderBy("keyword_id").collect()
    assert (empty.content_state, empty.post_count, empty.score) == ("empty", 0, 10)
    assert empty.search_to_post_ratio is None
    assert protected.content_state == "protected" and protected.post_count is None
    assert protected.search_to_post_ratio is None and protected.score is None
    assert available.post_count == 5 and available.search_to_post_ratio == 2
    assert empty.growth_rate is None and protected.growth_rate is None
    assert available.growth_rate == Decimal("-0.5") and available.zero_rate == Decimal("0.2")
    with db.connect() as conn:
        record = conn.execute(text("SELECT * FROM tmi_admin.trend_topics WHERE label='공개'")).one()
        assert Decimal(record.search_to_post_ratio) == available.search_to_post_ratio
        assert Decimal(json.loads(record.keywords)["zero_rate"]) == available.zero_rate

    monkeypatch.setattr(service, "utcnow", lambda: datetime(2026, 12, 29))
    with Session(db) as session:
        items = service.list_topics(session, DAY, 100, metrics=True)["items"]
        assert [item["term"] for item in items] == ["없음", "공개", "일부"]
        assert items[1]["searches"] == available.search_count
        assert items[1]["posts"] == available.post_count
        assert items[1]["growth_rate"] == float(available.growth_rate)
        assert items[1]["zero_rate"] == float(available.zero_rate)
        assert items[1]["search_to_post_ratio"] == float(available.search_to_post_ratio)

    # 실패한 최신 실행, 남은 이전 Gold 또는 누락된 트렌드가 기존 후보를 지우면 안 된다.
    for name, n, status in (
        ("trend_daily", 0, "failed"),
        ("search_daily", 0, "failed"),
        ("search_daily", 0, "success"),
    ):
        record_run(db, name, n, status)
        with pytest.raises(SystemExit, match=name):
            job.build(lake, db, DAY)
        record_run(db, name, len(searches) if name == "search_daily" else 7)
        assert lake.read(job.TABLE, [DAY]).count() == 3
        with Session(db) as s:
            assert service.list_topics(s, DAY, 100, metrics=True)["items"] == items

    # 두 작업은 성공했지만 심사에서 모두 빠졌을 때만 정상 0개로 교체한다.
    with db.begin() as c:
        c.execute(text("UPDATE tmi.search_keywords SET review_status='excluded'"))
    assert job.build(lake, db, DAY) == 0
    assert lake.read(job.TABLE, [DAY]).isEmpty()
    with Session(db) as s:
        assert not service.list_topics(s, DAY, 100, metrics=True)["items"]
