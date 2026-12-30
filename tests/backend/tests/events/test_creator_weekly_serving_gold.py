"""실제 Gold 완료본을 같은 배치에서 MariaDB에 게시하는 흐름을 검증한다.

pyspark 3.5.8·Java 17과 격리 MariaDB(CREATOR_TEST_ADMIN_URL)가 있을 때만 돈다.
"""

import json
import os
from datetime import timedelta
from decimal import Decimal

import pytest
from sqlalchemy import bindparam, create_engine, text
from sqlalchemy.engine import make_url

from tests.events import test_creator_weekly as phase3
from tests.events.test_creator_weekly import MONDAY, SCHEMAS, SUNDAY, at, by_author, job
from tests.events.test_creator_weekly_gold import FACT_SUNDAY, FUTURE, confirm_day, seed_inputs

# isort: split
import creator_publication as gold  # noqa: E402
import creator_weekly_serving as serving  # noqa: E402
import daily  # noqa: E402
import lake_daily  # noqa: E402

spark = phase3.spark
store = phase3.store
OLDER = MONDAY - timedelta(weeks=1)
WEEKS = [OLDER, MONDAY, FUTURE]
CLEAN = [
    text(f"DELETE FROM tmi_admin.{table} WHERE week_start IN :weeks").bindparams(
        bindparam("weeks", expanding=True)
    )
    for table in ("creator_weekly", "creator_weekly_publications")
]


@pytest.fixture(autouse=True)
def fixture_clock(monkeypatch):
    for module in (job, serving):
        monkeypatch.setattr(module, "yesterday", lambda: FACT_SUNDAY)
    tick = at(FACT_SUNDAY, 30).replace(tzinfo=None)  # 운영 utcnow()처럼 naive UTC

    def next_tick():
        nonlocal tick
        tick += timedelta(seconds=1)
        return tick

    for module in (daily, lake_daily, gold, serving):
        monkeypatch.setattr(module, "utcnow", next_tick)


@pytest.fixture
def maria():
    supplied = os.environ.get("CREATOR_TEST_ADMIN_URL")
    if not supplied:
        pytest.skip("격리 MariaDB 테스트 연결이 없습니다.")
    url = make_url(supplied)
    assert url.host in {"127.0.0.1", "localhost"} and url.database == "tmi"
    engine = create_engine(url, pool_pre_ping=True)

    def clean():
        with engine.begin() as db:
            for statement in CLEAN:
                db.execute(statement, {"weeks": WEEKS})

    with engine.connect() as db:
        assert db.scalar(text("SELECT VERSION()")).startswith("10.11.")
    clean()
    try:
        yield engine
    finally:
        clean()
        engine.dispose()


def published(engine):
    with engine.connect() as db:
        rows = db.execute(
            text(
                "SELECT week_start, publication_id, is_final, row_count, source_fingerprint, "
                "quality_warning, published_at FROM tmi_admin.creator_weekly_publications "
                "WHERE week_start IN :weeks"
            ).bindparams(bindparam("weeks", expanding=True)),
            {"weeks": WEEKS},
        )
        return {row.week_start: row for row in rows}


def served(engine, monday):
    with engine.connect() as db:
        rows = db.execute(
            text("SELECT * FROM tmi_admin.creator_weekly WHERE week_start = :week"),
            {"week": monday},
        ).mappings()
        return {row["author_id"]: dict(row) for row in rows}


def failed_runs(engine):
    with engine.connect() as db:
        return db.scalar(
            text(
                "SELECT COUNT(*) FROM tmi_admin.pipeline_runs "
                "WHERE job = :job AND partition_dt = :week AND status = 'failed'"
            ),
            {"job": serving.RUN_JOB, "week": FUTURE},
        )


def assert_same(engine, lake, monday):
    """MariaDB 행이 게시본 Gold 행과 열마다 같고, 순증만 게시 때 더한다."""
    manifest = gold.publication(lake, monday)
    expected = by_author(gold.read_published(lake, manifest))
    actual = served(engine, monday)
    assert set(actual) == set(expected)
    for author, row in expected.items():
        got = actual[author]
        for name in serving.METRICS:
            if name == "follower_net":
                lost = row["lost_follower_count"]
                assert got[name] == (None if lost is None else row["received_follow_count"] - lost)
            elif name in serving.FLAGS:
                assert got[name] == (None if row[name] is None else int(row[name]))
            else:
                assert got[name] == row[name], name
    stored = published(engine)[monday]
    assert (stored.publication_id, bool(stored.is_final), stored.row_count) == (
        manifest["publication_id"],
        manifest["is_final"],
        manifest["row_count"],
    )
    assert stored.source_fingerprint == manifest["source_fingerprint"]
    return stored


def test_monday_runs_publish_gold_weeks_to_mariadb_and_retry_failed_loads(
    spark, store, maria, tmp_path, monkeypatch
):
    likes = seed_inputs(spark, store, tmp_path)
    for offset in range(20):
        confirm_day(maria, OLDER + timedelta(days=offset))

    made = job.run_day(spark, store, maria, SUNDAY)
    assert made[f"{serving.TABLE}/{OLDER}"] == 0  # 검증된 빈 확정 주
    assert made[f"{serving.TABLE}/{MONDAY}"] == 3
    weeks = published(maria)
    assert (weeks[OLDER].row_count, bool(weeks[OLDER].is_final)) == (0, True)
    first = assert_same(maria, store, MONDAY)
    assert not first.is_final
    assert [check["check_id"] for check in json.loads(first.quality_warning)] == ["DQ-CR03"]
    rows = served(maria, MONDAY)
    assert rows[1]["engagement_rate"] == Decimal("0.0200")
    assert rows[6]["follower_net"] == -1

    # 같은 원천으로 다시 돌리면 게시 번호와 시각이 그대로다.
    job.run_day(spark, store, maria, SUNDAY)
    assert published(maria)[MONDAY] == first

    # 7일 늦은 좋아요가 들어온 뒤 확정한다. 다음 주 MariaDB 쓰기는 한 번 실패시킨다.
    likes.append(("like", True, 3, 100, at(SUNDAY)))
    store.write(spark.createDataFrame(likes, SCHEMAS["reactions"]), "clean/reactions", SUNDAY)
    confirm_day(maria, FACT_SUNDAY)
    original = serving.insert
    failed_before = failed_runs(maria)

    def fail_next_week(db, table, columns, batch):
        if batch[0]["week_start"] == FUTURE:
            raise ValueError("다음 주 쓰기 실패 fixture")
        original(db, table, columns, batch)

    with monkeypatch.context() as patch:
        patch.setattr(serving, "insert", fail_next_week)
        with pytest.raises(SystemExit, match=f"{FUTURE}부터"):
            job.run_day(spark, store, maria, FACT_SUNDAY)
    final = assert_same(maria, store, MONDAY)
    assert (final.publication_id, bool(final.is_final)) == (2, True)
    assert served(maria, MONDAY)[1]["engagement_rate"] == Decimal("0.0300")
    assert FUTURE not in published(maria)
    gold_next = gold.publication(store, FUTURE)
    assert gold_next is not None

    # Gold는 바뀌지 않아 같은 번호를 유지하고, 지난번에 못 쓴 MariaDB 주만 채운다.
    job.run_day(spark, store, maria, FACT_SUNDAY)
    assert gold.publication(store, FUTURE) == gold_next
    assert published(maria)[MONDAY] == final
    following = assert_same(maria, store, FUTURE)
    assert served(maria, FUTURE)[1]["engagement_up_streak_weeks"] == 1
    with maria.connect() as db:
        computed = db.scalar(
            text(
                "SELECT computed_at FROM tmi_admin.creator_weekly_publications "
                "WHERE week_start = :week"
            ),
            {"week": FUTURE},
        )
        fresh = db.scalar(
            text("SELECT COUNT(*) FROM tmi_admin.aggregation_freshness WHERE pipeline = :job"),
            {"job": serving.JOB},
        )
    assert computed == serving.completed_manifest(gold_next).computed_at
    assert fresh == 0  # 관리자 상단 바의 최대 지연에 주 단위 행을 섞지 않는다
    assert failed_runs(maria) == failed_before + 1
    assert following.publication_id == gold_next["publication_id"]
