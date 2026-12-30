"""검색 품질의 검색 단위 계산과 날짜별 확정값 보호를 확인한다."""

import sys
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import IntegrityError

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "data-pipelines/transforms"))
import search_quality_hourly as job  # noqa: E402
from ad_mart import session  # noqa: E402
from lake import Lake  # noqa: E402

DAY = date(2026, 12, 28)
START = datetime(2026, 12, 27, 15)  # 한국 시간 28일 0시
END = START + timedelta(days=1)
NOW = END + timedelta(hours=6)


@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    with engine.begin() as conn:
        conn.execute(text("ATTACH DATABASE ':memory:' AS tmi_admin"))
        conn.execute(text("ATTACH DATABASE ':memory:' AS tmi"))
        conn.execute(text("CREATE TABLE tmi.search_keywords (id INTEGER PRIMARY KEY)"))
        conn.execute(text("INSERT INTO tmi.search_keywords VALUES (7),(8)"))
        conn.execute(
            text(
                "CREATE TABLE tmi_admin.dq_checks (check_id PRIMARY KEY, dataset, "
                "rule, threshold, severity, affects_metrics)"
            )
        )
        conn.execute(
            text(
                "CREATE TABLE tmi_admin.dq_check_runs (id INTEGER PRIMARY KEY, check_id, "
                "partition_dt, status, observed, expected, run_at)"
            )
        )
        conn.execute(
            text(
                "CREATE TABLE tmi_admin.search_quality_hourly ("
                "bucket_start, keyword_id, searches, zero_results, clicks, clicked_searches, "
                "reacted_searches, is_provisional, computed_at NOT NULL, "
                "PRIMARY KEY (bucket_start, keyword_id))"
            )
        )
        conn.execute(
            text(
                "CREATE TABLE tmi_admin.pipeline_runs ("
                "id INTEGER PRIMARY KEY, job, partition_dt, status, rows_written, "
                "is_backfill, started_at, ended_at)"
            )
        )
    yield engine
    engine.dispose()


def run_log(engine, day=DAY, job_name="search_daily", status="success", n=10):
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO tmi_admin.pipeline_runs (job, partition_dt, status, rows_written) "
                "VALUES (:job, :day, :status, :rows)"
            ),
            {"job": job_name, "day": day, "status": status, "rows": n},
        )


def saved(engine):
    with engine.connect() as conn:
        return conn.execute(
            text("SELECT * FROM tmi_admin.search_quality_hourly ORDER BY bucket_start, keyword_id")
        ).all()


def counts(**changes):
    return {
        "bucket_start": START,
        "keyword_id": 7,
        "searches": 10,
        "zero_results": 2,
        "clicks": 5,
        "clicked_searches": 4,
        "reacted_searches": 1,
        "is_provisional": False,
    } | changes


def test_failed_partial_or_provisional_replacement_preserves_final_rows(db):
    job.save(db, DAY, [counts()], NOW)
    before = saved(db)
    for rejected in (
        [],
        [counts(is_provisional=True)],
        [counts(keyword_id=9, is_provisional=True)],
        [counts(bucket_start=END)],
        [counts(), counts()],
        [counts(zero_results=7)],
        [counts(clicks=3)],
        [counts(reacted_searches=5)],
    ):
        with pytest.raises(SystemExit):
            job.save(db, DAY, rejected, NOW)
        assert saved(db) == before
    # 삭제 뒤 입력이 실패해도 전체 트랜잭션은 되돌아간다.
    with pytest.raises(IntegrityError):
        job.save(db, DAY, [counts()], None)
    assert saved(db) == before


def test_missing_and_failed_gold_are_not_published(db):
    class Missing:
        def has(self, table, day):
            return False

    job.save(db, DAY, [counts()], NOW)
    before = saved(db)
    run_log(db)
    with pytest.raises(SystemExit, match="_SUCCESS"):
        job.build(Missing(), db, DAY)
    run_log(db, status="failed")
    with pytest.raises(SystemExit, match="search_daily"):
        job.build(Missing(), db, DAY)
    assert saved(db) == before


def test_only_changed_past_partitions_are_rebuilt(db):
    last = DAY + timedelta(days=2)
    run_log(db)
    run_log(db, last)
    assert job.targets(db, last) == [DAY]
    run_log(db, job_name=job.JOB)
    assert job.targets(db, last) == []
    run_log(db)  # 늦은 클릭을 반영해 Gold가 다시 쓰였다.
    run_log(db, job_name=job.JOB, status="failed")
    assert job.targets(db, last) == [DAY]


@pytest.mark.parametrize("status", ["failed", "running"])
def test_schedule_does_not_retry_missing_or_unsuccessful_partitions(db, status):
    from search_schedule import FIRST_DAY, successful_updates

    one = timedelta(days=1)
    past = FIRST_DAY
    last = past + one
    for day in (past - one, past):
        run_log(db, day)
        run_log(db, day, job.JOB)
        run_log(db, day)
        run_log(db, day, "lake_daily")
    assert job.targets(db, last, scheduled=True) == [past]
    assert successful_updates(db, "search_daily", [past]) == []  # 다음 날 실버 없음
    run_log(db, last, "lake_daily")
    assert successful_updates(db, "search_daily", [past]) == [past]
    run_log(db, last, "lake_daily", status)
    assert successful_updates(db, "search_daily", [past]) == []
    run_log(db, past, job.JOB, status)
    assert job.targets(db, last, scheduled=True) == []
    run_log(db, past, job.JOB)
    run_log(db, past, status=status)
    assert job.targets(db, last, scheduled=True) == []
    run_log(db, last)
    assert job.targets(db, last + one, scheduled=True) == []  # 어제 품질 미실행


def test_manual_run_is_scoped_and_default_rebuilds_changed_dates(db, monkeypatch):
    last = DAY + timedelta(days=2)
    run_log(db)
    run_log(db, last)
    requested = []

    def build(store, engine, day):
        requested.append(day)
        return 1

    monkeypatch.setenv("ANALYTICS_DATABASE_URL", "sqlite://")
    monkeypatch.setenv("LAKE_DIR", "file:///unused")
    monkeypatch.setattr(job, "create_engine", lambda url: db)
    monkeypatch.setattr(job, "session", lambda name: SimpleNamespace(stop=lambda: None))
    monkeypatch.setattr(job, "Lake", lambda spark, root: None)
    monkeypatch.setattr(job, "build", build)
    monkeypatch.setattr(job, "yesterday", lambda: last)
    monkeypatch.setattr(sys, "argv", [job.JOB, "--date", DAY.isoformat()])
    job.main()
    assert requested == [DAY]
    run_log(db)
    requested.clear()
    monkeypatch.setattr(sys, "argv", [job.JOB])
    job.main()
    assert requested == [last, DAY]
    assert job.targets(db, last) == []


@pytest.fixture(scope="module")
def spark():
    pytest.importorskip("pyspark")
    made = session("search-quality-test")
    made.sparkContext.setLogLevel("ERROR")
    yield made
    made.stop()


def facts(spark, records):
    return spark.createDataFrame(
        records,
        "search_id STRING, keyword_id BIGINT, searched_at TIMESTAMP, result_count INT, "
        "is_zero_result BOOLEAN, click_count BIGINT, is_reacted BOOLEAN, is_final BOOLEAN",
    )


def search(key, at=START, keyword=7, zero=False, clicks=0, reacted=False, final=True):
    return (
        str(key),
        keyword,
        at.replace(tzinfo=UTC),
        0 if zero else 4,
        zero,
        clicks,
        reacted,
        final,
    )


def test_search_based_ratios_and_late_click_use_utc_search_hour(spark, tmp_path, db):
    store = Lake(spark, tmp_path.as_uri())
    sample = [
        search(n, zero=n >= 8, clicks=2 if n == 0 else int(n < 4), reacted=n == 0)
        for n in range(10)
    ]
    # 첫 검색에서 결과가 없다가 탭을 바꿔 누른 클릭은 클릭률 분자에서 뺀다.
    sample.append(search(10, keyword=8, zero=True, clicks=1, reacted=True))
    sample.append(search(11, at=END - timedelta(minutes=55)))
    pending = search(12, at=END - timedelta(seconds=1), final=False)
    run_log(db, n=13)
    store.write(facts(spark, [*sample, pending]), job.FACT, DAY)
    job.save(db, DAY + timedelta(days=1), [counts(bucket_start=END)], NOW)
    assert job.build(store, db, DAY) == 3
    first, empty, last, tomorrow = saved(db)
    assert first.bucket_start == "2026-12-27 15:00:00"
    assert first.searches == 10 and first.clicks == 5 and not first.is_provisional
    assert first.zero_results / first.searches == 0.2
    assert first.clicked_searches / (first.searches - first.zero_results) == 0.5
    assert first.reacted_searches / first.clicked_searches == 0.25
    assert (empty.searches, empty.zero_results, empty.clicks) == (1, 1, 1)
    assert empty.clicked_searches == empty.reacted_searches == 0
    assert last.bucket_start == "2026-12-28 14:00:00"
    assert last.searches == 2 and last.is_provisional and last.clicks == 0
    assert tomorrow.bucket_start == "2026-12-28 15:00:00"

    # 자정 뒤 도착한 클릭이 전날 검색에 붙은 Gold. 같은 날짜를 다시 써도 누적되지 않는다.
    final = search(12, at=END - timedelta(seconds=1), clicks=1)
    store.write(facts(spark, [*sample, final]), job.FACT, DAY)
    run_log(db, n=13)
    for _ in range(2):
        assert job.build(store, db, DAY) == 3
        last, untouched = saved(db)[-2:]
        assert not last.is_provisional and last.clicked_searches == last.clicks == 1
        assert last.reacted_searches == 0 and tomorrow == untouched

    before = saved(db)
    run_log(db, n=14)  # 소스 실행 기록보다 파일에서 읽은 검색이 적다.
    with pytest.raises(SystemExit):
        job.build(store, db, DAY)
    assert saved(db) == before
    with db.connect() as conn:
        assert (
            conn.scalar(
                text(
                    "SELECT status FROM tmi_admin.dq_check_runs WHERE "
                    "check_id='DQ-C09' ORDER BY id DESC LIMIT 1"
                )
            )
            == "fail"
        )
    store.write(facts(spark, [*sample, final, final]), job.FACT, DAY)
    with pytest.raises(SystemExit):
        job.build(store, db, DAY)
    assert saved(db) == before
    with db.connect() as conn:
        assert (
            conn.scalar(
                text(
                    "SELECT status FROM tmi_admin.dq_check_runs WHERE "
                    "check_id='DQ-U09' ORDER BY id DESC LIMIT 1"
                )
            )
            == "fail"
        )


def test_repeated_or_malformed_searches_cannot_change_denominators(spark):
    for bad in (
        [search(1), search(1, keyword=9)],
        [search(2, at=END)],
        [search(3, reacted=True)],
        [search(4, clicks=-1)],
        [search(5, final=None)],
    ):
        with pytest.raises(SystemExit):
            job.aggregate(facts(spark, bad), DAY, len(bad))


def test_successful_empty_gold_does_not_erase_existing_data(spark, tmp_path, db):
    store = Lake(spark, tmp_path.as_uri())
    store.write(facts(spark, []), job.FACT, DAY)
    run_log(db, n=0)
    assert job.build(store, db, DAY) == 0
    job.save(db, DAY, [counts()], NOW)
    with pytest.raises(SystemExit):
        job.build(store, db, DAY)
    assert len(saved(db)) == 1


def test_critical_checks_block_publication_and_preserve_failure_history(db, monkeypatch, capsys):
    store = SimpleNamespace(has=lambda *_: True, read=lambda *_: object())
    run_log(db)
    job.save(db, DAY, [counts()], NOW)
    before = saved(db)
    for row in (counts(keyword_id=123456), counts(reacted_searches=30), counts()):

        def sample(*args, current=row, **kwargs):
            return [current]

        monkeypatch.setattr(job, "aggregate", sample)
        if row != counts():
            with pytest.raises(SystemExit):
                job.build(store, db, DAY)
            assert saved(db) == before
        else:
            assert job.build(store, db, DAY) == 1
    assert "123456" not in capsys.readouterr().out
    with db.connect() as c:
        results = c.execute(
            text("SELECT check_id, status FROM tmi_admin.dq_check_runs ORDER BY id")
        ).all()
    for rule in ("DQ-R07", "DQ-S14"):
        assert (rule, "fail") in results
        assert [status for name, status in results if name == rule][-1] == "pass"
