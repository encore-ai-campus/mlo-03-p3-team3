"""작성자 Gold의 주간 저장, 확정 이력, 품질 검사를 검증한다."""

import json
import os
import shutil
from datetime import timedelta, timezone
from decimal import Decimal
from pathlib import Path
from time import perf_counter
from unittest.mock import MagicMock

import pytest
from sqlalchemy import create_engine, event, text

from tests.events.test_creator_weekly import (
    FOLLOWS,
    MONDAY,
    POSTS,
    ROOT,
    SCHEMAS,
    SUNDAY,
    at,
    by_author,
    job,
)

# isort: split
import creator_publication as gold
import daily
import lake_daily
from lake_daily import save_checks, status_of
from mart import build as build_daily

FUTURE = MONDAY + timedelta(weeks=1)
FACT_SUNDAY = FUTURE + timedelta(days=6)
MEMBERS = (
    "user_id BIGINT, status STRING, is_virtual BOOLEAN, suspended_until TIMESTAMP, joined_date DATE"
)


@pytest.fixture(autouse=True)
def fixture_clock(monkeypatch):
    monkeypatch.setattr(job, "yesterday", lambda: FACT_SUNDAY)
    tick = at(FACT_SUNDAY, 30).replace(tzinfo=None)  # daily.utcnow()처럼 naive UTC

    def next_tick():
        nonlocal tick
        tick += timedelta(seconds=1)
        return tick

    monkeypatch.setattr(daily, "utcnow", next_tick)
    monkeypatch.setattr(lake_daily, "utcnow", next_tick)
    monkeypatch.setattr(gold, "utcnow", next_tick)
    # MariaDB 게시는 test_creator_weekly_serving_gold.py가 확인한다. 여기서는 Gold만 본다.
    monkeypatch.setattr(job.serving, "publish_completed", lambda *_: 0)
    monkeypatch.setattr(job.serving, "prune_weeks", lambda _engine: 0)


def test_gold_key_and_quality_threshold():
    tables = json.loads((ROOT / "contracts/lake/tables.json").read_text(encoding="utf-8"))
    fact = tables["mart.fact_creator_week"]
    assert (fact["job"], fact["status"], fact["key"]) == (job.JOB, "built", ["dt", "author_id"])
    assert status_of("DQ-CR03", 0.01) == "pass"
    assert status_of("DQ-CR03", 0.010001) == "fail"


@pytest.fixture
def quality_db(tmp_path):
    """MariaDB URL을 넣으면 기존 설치본을 올린 격리 컨테이너에서 확인한다."""
    url = os.getenv("CREATOR_WEEKLY_TEST_DATABASE_URL")
    engine = create_engine(url or "sqlite://")
    if url is None:

        @event.listens_for(engine, "connect")
        def attach(connection, _record):
            for name in ("tmi", "tmi_admin"):
                connection.execute(f"ATTACH DATABASE '{tmp_path / name}.db' AS {name}")

        with engine.begin() as db:
            db.execute(
                text(
                    "CREATE TABLE tmi.follows (follower_id BIGINT, followee_id BIGINT, "
                    "created_at DATETIME, PRIMARY KEY (follower_id, followee_id))"
                )
            )
            db.execute(
                text(
                    "CREATE TABLE tmi_admin.pipeline_runs (id INTEGER PRIMARY KEY, job TEXT, "
                    "partition_dt DATE, is_backfill BOOLEAN, status TEXT, rows_written BIGINT, "
                    "started_at DATETIME, ended_at DATETIME)"
                )
            )
            db.execute(
                text(
                    "CREATE TABLE tmi_admin.dq_checks (check_id TEXT PRIMARY KEY, dataset TEXT, "
                    "rule TEXT, threshold REAL, severity TEXT, affects_metrics TEXT)"
                )
            )
            db.execute(
                text(
                    "CREATE TABLE tmi_admin.dq_check_runs (id INTEGER PRIMARY KEY, "
                    "check_id TEXT, partition_dt DATE, status TEXT, observed REAL, expected REAL, "
                    "run_at DATETIME)"
                )
            )
    yield engine
    engine.dispose()


def confirm_day(engine, day):
    with job.recorded(engine, "lake_daily", day):
        save_checks(engine, day, {"DQ-C03": 1, "DQ-C04": 0, "DQ-U03": 0})


def saved(store, monday):
    return gold.read_published(store, gold.publication(store, monday))


def test_daily_proof_rejects_a_run_started_before_the_receive_window_closed(
    quality_db, monkeypatch
):
    with monkeypatch.context() as patch:
        patch.setattr(daily, "utcnow", lambda: at(SUNDAY, 22).replace(tzinfo=None))
        confirm_day(quality_db, SUNDAY)
    with pytest.raises(ValueError, match="마감 증빙"):
        job.daily_proof(quality_db, [SUNDAY], SUNDAY)
    confirm_day(quality_db, SUNDAY)
    assert job.daily_proof(quality_db, [SUNDAY], SUNDAY)["receive_day"] == SUNDAY.isoformat()


def test_run_times_compare_as_naive_utc_with_or_without_an_offset():
    """마감 증빙은 DB가 naive UTC를 주든 시간대가 붙은 값을 주든 같은 시각으로 비교한다."""
    close = at(SUNDAY, 24)
    naive = close.replace(tzinfo=None)
    assert job.naive_utc(naive) == job.naive_utc(close) == naive
    assert job.naive_utc(str(close)) == naive
    assert job.naive_utc(close.astimezone(timezone(timedelta(hours=9)))) == naive


def seed_inputs(spark, store, tmp_path):
    """3주 원천을 만들되 기록 없는 날은 같은 빈 Parquet를 복사한다."""
    older = MONDAY - timedelta(weeks=1)
    all_days = [older + timedelta(days=offset) for offset in range(21)]
    schemas = {f"clean/{name}": schema for name, schema in SCHEMAS.items()}
    schemas.update(
        {
            job.ACTIONS: job.COPY[0],
            job.CLEAN_EVENTS: "event_id STRING",
            job.RAW: "message_key STRING",
        }
    )
    for index, (table, schema) in enumerate(schemas.items()):
        empty = tmp_path / f"empty-{index}"
        spark.createDataFrame([], schema).write.parquet(empty.as_uri())
        for day in all_days:
            shutil.copytree(empty, Path(store.path(table, day).removeprefix("file://")))

    for sunday in (SUNDAY - timedelta(weeks=1), SUNDAY, FACT_SUNDAY):
        people = [(author, "active", author == 2, None, older) for author in range(1, 9)]
        store.write(spark.createDataFrame(people, MEMBERS), job.USERS, sunday)
        posts = [
            (100, 1, "active"),
            (110, 1, "ad"),
            (200, 2, "active"),
            (800, 8, "ad"),
            (900, 9, "active"),
        ]
        store.write(spark.createDataFrame(posts, POSTS), job.POSTS, sunday)
        follows = [(4, 2, at(older)), (4, 5, at(older)), (4, 6, at(older))]
        if sunday >= SUNDAY:
            follows = [(4, 2, at(older)), (4, 5, at(older)), (3, 1, at(SUNDAY))]
        store.write(spark.createDataFrame(follows, FOLLOWS), job.FOLLOWS, sunday)

    exposed = [(2, "virtual-2", 100, "home_latest", at(SUNDAY))] * 100
    exposed += [(1, "member-1", 200, "home_latest", at(SUNDAY))] * 99
    exposed += [(2, "virtual-2", 777, "home_latest", at(SUNDAY))] * 3
    exposed += [(9, "operator", 200, "home_latest", at(SUNDAY))] * 2
    exposed += [
        (None, "guest", 200, "home_latest", at(SUNDAY)),
        (2, "virtual-2", 200, "home_latest", at(SUNDAY)),
        (1, "member-1", 200, "post_detail", at(SUNDAY)),
    ]
    store.write(
        spark.createDataFrame(exposed, SCHEMAS["post_exposures"]), "clean/post_exposures", SUNDAY
    )
    views = [(1, "member-1", 200, at(SUNDAY)), (9, "operator", 200, at(SUNDAY))]
    store.write(spark.createDataFrame(views, SCHEMAS["post_views"]), "clean/post_views", SUNDAY)
    changes = [
        ("post.created", 100, 1, at(SUNDAY)),
        ("post.created", 200, 2, at(SUNDAY)),
        ("post.created", 800, 8, at(SUNDAY)),
        ("post.created", 900, 9, at(SUNDAY)),
        ("post.hidden", 100, 1, at(SUNDAY)),
        ("post.hidden", 110, 1, at(SUNDAY)),
    ]
    store.write(
        spark.createDataFrame(changes, SCHEMAS["post_changes"]), "clean/post_changes", SUNDAY
    )
    actions = [
        (1, "warn", "user", 3, at(SUNDAY)),
        (2, "hide", "post", 100, at(SUNDAY)),
        (3, "hide", "post", 110, at(SUNDAY)),
        (4, "warn", "comment", 1100, at(SUNDAY)),
        (5, "warn", "comment", 7770, at(SUNDAY)),
    ]
    store.write(spark.createDataFrame(actions, job.COPY[0]), job.ACTIONS, SUNDAY)
    old_comment = [
        ("comment.captured", 1100, 110, 1, at(SUNDAY)),
        ("comment.captured", 7770, 777, 1, at(SUNDAY)),
    ]
    store.write(
        spark.createDataFrame(old_comment, SCHEMAS["comment_changes"]),
        "clean/comment_changes",
        SUNDAY,
    )
    follow = [("follow", True, 3, 1, at(SUNDAY))]
    store.write(spark.createDataFrame(follow, SCHEMAS["relations"]), "clean/relations", SUNDAY)
    likes = [
        ("like", True, 2, 100, at(SUNDAY)),
        ("like", True, 2, 100, at(SUNDAY, 13)),
        ("like", True, 1, 100, at(SUNDAY)),
        ("like", True, 2, 800, at(SUNDAY)),
        ("bookmark", True, 2, 100, at(SUNDAY)),
    ]
    store.write(spark.createDataFrame(likes, SCHEMAS["reactions"]), "clean/reactions", SUNDAY)
    exposures = [(2, "virtual-2", 100, "home_latest", at(FUTURE))]
    store.write(
        spark.createDataFrame(exposures * 100, SCHEMAS["post_exposures"]),
        "clean/post_exposures",
        FUTURE,
    )
    comments = [("comment.created", index, 100, 2, at(FUTURE)) for index in range(1, 5)]
    store.write(
        spark.createDataFrame(comments, SCHEMAS["comment_changes"]), "clean/comment_changes", FUTURE
    )
    return likes


def read_quality(engine, monday):
    with engine.connect() as db:
        results = db.execute(
            text(
                "SELECT c.check_id, c.severity, r.status, r.observed "
                "FROM tmi_admin.dq_checks c JOIN tmi_admin.dq_check_runs r USING (check_id) "
                "WHERE r.partition_dt = :week AND c.check_id LIKE 'DQ-CR%'"
            ),
            {"week": monday},
        )
        return {
            name: (severity, status, None if value is None else float(value))
            for name, severity, status, value in results
        }


@pytest.mark.slow
def test_monday_overwrites_provisional_with_final_and_uses_the_new_value(
    spark, store, quality_db, tmp_path, monkeypatch
):
    likes = seed_inputs(spark, store, tmp_path)
    older = MONDAY - timedelta(weeks=1)
    for offset in range(20):
        confirm_day(quality_db, older + timedelta(days=offset))

    start = perf_counter()
    made = job.run_day(spark, store, quality_db, SUNDAY)
    first_run = perf_counter() - start
    assert [key for key in made if not key.startswith(job.serving.TABLE)] == [
        job.ACTIONS,
        f"{job.FACT}/dt={older}",
        f"{job.FACT}/dt={MONDAY}",
    ]
    old_final = gold.publication(store, older)
    assert old_final["is_final"] and old_final["row_count"] == 0
    previous = gold.publication(store, MONDAY)
    provisional = saved(store, MONDAY)
    before = by_author(provisional)
    assert set(before) == {1, 2, 6}
    assert not previous["is_final"]
    assert before[1]["engagement_rate"] == Decimal("0.0200")
    assert before[1]["follower_count"] == before[1]["received_follow_count"] == 1
    assert before[1]["hidden_post_count"] == 1
    assert before[1]["sanction_count"] == 2  # 글 숨김 1건, 부모 글만 확인할 수 없는 댓글 제재 1건
    assert before[2]["engagement_rate"] is None and before[2]["is_virtual"] is True
    assert (before[2]["received_exposure_count"], before[2]["received_view_count"]) == (99, 1)
    assert before[2]["viewer_count"] == 1
    assert before[2]["follower_count"] == 1 and before[2]["post_count"] == 1
    assert before[6]["lost_follower_count"] == 1 and before[6]["follower_count"] == 0
    assert previous["activity"]["deduplicated_pairs"] == {"bookmark": 0, "like": 1}
    types = dict(provisional.dtypes)
    assert types["dt"] == "date" and types["author_id"] == "bigint"
    assert types["engagement_rate"] == types["engagement_change_ratio"] == "decimal(7,4)"
    assert types["sanction_count"] == types["history_week_count"] == "int"
    assert types["is_suspended"] == types["is_virtual"] == types["is_final"] == "boolean"
    rules = read_quality(quality_db, MONDAY)
    assert rules["DQ-CR01"] == rules["DQ-CR02"] == ("critical", "pass", 0.0)
    assert rules["DQ-CR03"][:2] == ("warning", "fail")
    assert rules["DQ-CR03"][2] == pytest.approx(3 / 214)
    assert rules["DQ-CR04"] == ("warning", "pass", 0.0)
    build_daily(spark, store, SUNDAY, {777})
    daily = store.read("mart/post_daily", [SUNDAY])
    totals = daily.selectExpr(
        "sum(exposures)", "sum(views)", "sum(likes)", "sum(bookmarks)"
    ).first()
    assert tuple(totals) == (204, 2, 4, 1)

    # 완료 마커와 이전 검사값이 남았어도 수신일 최신 실행이 실패하면 두 주를 모두 보존한다.
    confirm_day(quality_db, FACT_SUNDAY)
    with pytest.raises(RuntimeError), job.recorded(quality_db, "lake_daily", FACT_SUNDAY):
        raise RuntimeError("수신 실패")
    with pytest.raises(SystemExit, match="최신 lake_daily 수신 실행"):
        job.run_day(spark, store, quality_db, FACT_SUNDAY)
    assert gold.publication(store, MONDAY) == previous
    assert gold.publication(store, FUTURE) is None
    # 최신 실행이 성공이어도 그 실행의 중요 검사 누락 또는 실패는 차단한다.
    with job.recorded(quality_db, "lake_daily", FACT_SUNDAY):
        save_checks(quality_db, FACT_SUNDAY, {"DQ-C03": 0, "DQ-C04": 0, "DQ-U03": 0})
    with pytest.raises(SystemExit, match="중요 검사"):
        job.run_day(spark, store, quality_db, FACT_SUNDAY)
    assert gold.publication(store, MONDAY) == previous
    assert gold.publication(store, FUTURE) is None

    # 마지막 수신일에 7일 늦게 도착한 좋아요가 원래 일요일 파티션에 들어온 상태다.
    likes.append(("like", True, 3, 100, at(SUNDAY)))
    store.write(spark.createDataFrame(likes, SCHEMAS["reactions"]), "clean/reactions", SUNDAY)
    confirm_day(quality_db, FACT_SUNDAY)
    start = perf_counter()
    job.run_day(spark, store, quality_db, FACT_SUNDAY)
    final_run = perf_counter() - start
    confirmed = by_author(saved(store, MONDAY))
    following = by_author(saved(store, FUTURE))
    final = gold.publication(store, MONDAY)
    next_week = gold.publication(store, FUTURE)
    assert final["publication_id"] == previous["publication_id"] + 1
    assert final["source_fingerprint"] != previous["source_fingerprint"]
    assert final["source_versions"]["daily_proof"]["receive_day"] == FACT_SUNDAY.isoformat()
    assert (
        next_week["source_versions"]["prior_publications"][MONDAY.isoformat()]
        == (final["source_fingerprint"])
    )
    assert by_author(gold.read_published(store, previous)) == before
    assert set(confirmed) == set(before)
    assert {row["is_final"] for row in confirmed.values()} == {True}
    assert confirmed[1]["engagement_rate"] == Decimal("0.0300")
    assert confirmed[1]["received_like_count"] == 2
    assert following[1]["engagement_rate"] == Decimal("0.0400")
    assert following[1]["engagement_up_streak_weeks"] == 1
    assert following[1]["history_week_count"] == 3
    assert following[1]["is_final"] is False

    start = perf_counter()
    job.run_day(spark, store, quality_db, FACT_SUNDAY)
    retry_run = perf_counter() - start
    assert gold.publication(store, MONDAY) == final
    assert gold.publication(store, FUTURE) == next_week
    assert job.build_week(spark, store, quality_db, older, False) == 0
    assert gold.publication(store, older) == old_final
    assert job.build_week(spark, store, quality_db, MONDAY, False) == 0
    with pytest.raises(RuntimeError), job.recorded(quality_db, "lake_daily", FACT_SUNDAY):
        raise RuntimeError("두 주 게시 뒤 수신 재시도 실패")
    with pytest.raises(SystemExit, match="최신 lake_daily 수신 실행"):
        job.run_day(spark, store, quality_db, FACT_SUNDAY)
    assert gold.publication(store, MONDAY) == final
    assert gold.publication(store, FUTURE) == next_week
    confirm_day(quality_db, FACT_SUNDAY)

    original_linked = job.linked
    with monkeypatch.context() as patch:
        patch.setattr(
            job, "linked", lambda *args: original_linked(*args).where("act <> 'bookmarks'")
        )
        with pytest.raises(ValueError, match="DQ-CR02"):
            job.build_week(spark, store, quality_db, MONDAY, True)
    assert read_quality(quality_db, MONDAY)["DQ-CR02"] == ("critical", "pass", 0.0)
    assert gold.publication(store, MONDAY) == final

    # 과거 마감일 재실행으로 확정 원천을 정정하면 다음 주의 연속 상승도 다시 계산한다.
    likes.append(("like", True, 4, 100, at(SUNDAY)))
    store.write(spark.createDataFrame(likes, SCHEMAS["reactions"]), "clean/reactions", SUNDAY)
    job.run_day(spark, store, quality_db, SUNDAY)
    assert gold.publication(store, MONDAY)["publication_id"] == final["publication_id"] + 1
    assert gold.publication(store, FUTURE)["publication_id"] == next_week["publication_id"] + 1
    assert by_author(saved(store, MONDAY))[1]["engagement_rate"] == Decimal("0.0400")
    assert by_author(saved(store, FUTURE))[1]["engagement_up_streak_weeks"] == 0
    print(
        f"잠정 {len(before)}행, 확정 {len(confirmed)}행, 다음 잠정 {len(following)}행, "
        f"반응률 {before[1]['engagement_rate']} → {confirmed[1]['engagement_rate']}, "
        f"DQ-CR03 {rules['DQ-CR03'][2]:.6f}, DQ-CR04 차이 {rules['DQ-CR04'][2]:g}명. "
        f"첫 월요일 {first_run:.2f}초, 둘째 월요일 {final_run:.2f}초, 재실행 {retry_run:.2f}초"
    )


def base_row(author, posts=1, exposures=100, reactions=5, monday=MONDAY):
    counts = dict.fromkeys(job.COUNTS, 0)
    counts.update(
        post_count=posts, received_exposure_count=exposures, received_like_count=reactions
    )
    return (monday, author, *counts.values(), 0, 0, False, False)


BASE_SCHEMA = (
    "dt DATE, author_id BIGINT, "
    + ", ".join(f"{name} BIGINT" for name in job.COUNTS)
    + ", follower_count BIGINT, lost_follower_count BIGINT, "
    "is_suspended BOOLEAN, is_virtual BOOLEAN"
)


def member_dates(spark, store, *authors):
    members = [(author, "active", False, None, joined) for author, joined in authors]
    store.write(spark.createDataFrame(members, MEMBERS), job.USERS, SUNDAY)


def test_rolling_metrics_use_calendar_weeks_raw_totals_and_final_rows(spark, store):
    early = MONDAY - timedelta(weeks=9)
    member_dates(
        spark, store, (1, early), (2, early), (3, early), (4, SUNDAY), (5, early), (6, early)
    )
    current = spark.createDataFrame(
        [
            base_row(1, exposures=300, reactions=1),
            base_row(2, reactions=0),
            base_row(3, exposures=99),
            base_row(4),
            base_row(5),
            base_row(6),
        ],
        BASE_SCHEMA,
    )
    finalized = {}
    for n in range(1, 9):
        day = MONDAY - timedelta(weeks=n)
        rows = (
            []
            if n == 3
            else [
                base_row(
                    author, posts=int(n % 2 == 1), exposures=100 * n, reactions=2 * n, monday=day
                )
                for author in (1, 2, 4)
            ]
        )
        if n == 1:
            rows.extend(
                [
                    base_row(5, exposures=99, reactions=1, monday=day),
                    base_row(6, exposures=100, reactions=1, monday=day),
                ]
            )
        frame = spark.createDataFrame(rows, BASE_SCHEMA).selectExpr(
            "*", "true AS is_final", "2 AS engagement_up_streak_weeks"
        )
        path = store.path(f"history-{n}")
        frame.write.parquet(path)
        finalized[day] = {"partition": path}
    found = by_author(job.growth(store, current, MONDAY, False, finalized))
    assert found[1]["engagement_change_ratio"] == Decimal("0.1667")
    assert found[1]["engagement_up_streak_weeks"] == 0
    assert found[1]["active_week_count_8w"] == 4
    assert found[1]["history_week_count"] == 8
    assert found[2]["engagement_rate"] == Decimal("0.0000")
    assert found[2]["engagement_change_ratio"] is None
    assert found[3]["engagement_rate"] is None
    assert found[3]["history_week_count"] == 8
    assert found[4]["history_week_count"] == found[4]["active_week_count_8w"] == 1
    assert found[4]["engagement_change_ratio"] is None
    assert set(found) == {1, 2, 3, 4, 5, 6}
    assert found[5]["engagement_rate"] == found[6]["engagement_rate"] == Decimal("0.0500")
    assert found[5]["engagement_change_ratio"] is None
    assert found[6]["engagement_change_ratio"] == Decimal("5.0000")
    finalized.pop(MONDAY - timedelta(weeks=3))
    missing = by_author(job.growth(store, current, MONDAY, False, finalized))
    assert missing[1]["history_week_count"] == 7
    assert missing[1]["engagement_change_ratio"] is None


def test_unrepresentable_ratio_stops_instead_of_becoming_null(spark, store):
    from pyspark.errors import PythonException

    member_dates(spark, store, (1, MONDAY))
    current = spark.createDataFrame([base_row(1, reactions=100_000)], BASE_SCHEMA)
    with pytest.raises(PythonException, match="DECIMAL"):
        job.growth(store, current, MONDAY, False, {}).collect()


def test_staging_write_and_rename_failures_preserve_the_published_week(spark, store, monkeypatch):
    from py4j.protocol import Py4JJavaError
    from pyspark.sql import functions as F

    member_dates(spark, store, (1, MONDAY), (2, MONDAY))
    initial = spark.createDataFrame([base_row(1)], BASE_SCHEMA)
    initial = job.growth(store, initial, MONDAY, False, {})
    info = {"contents": gold.contents(initial, MONDAY, False), "source_fingerprint": "first"}
    first = gold.publish(store, initial, MONDAY, False, None, info)
    assert first["row_count"] == first["publication_id"] == 1
    new = spark.createDataFrame([base_row(2)], BASE_SCHEMA)
    new = job.growth(store, new, MONDAY, True, {})
    other = {"contents": gold.contents(new, MONDAY, True), "source_fingerprint": "next"}
    original_write = store.write
    original_rename = gold.rename_generation

    def broken_write(frame, table, day):
        broken = frame.withColumn(
            "post_count",
            F.when(F.col("author_id") == 2, F.raise_error("Spark 쓰기 실패")).otherwise(1),
        )
        original_write(broken, table, day)

    def broken_rename(*args):
        raise RuntimeError("게시 전환 실패")

    for target, name, failure, error in (
        (store, "write", broken_write, Py4JJavaError),
        (gold, "rename_generation", broken_rename, RuntimeError),
    ):
        with monkeypatch.context() as patch:
            patch.setattr(target, name, failure)
            with pytest.raises(error, match="실패"):
                gold.publish(store, new, MONDAY, True, first, other)
        assert gold.publication(store, MONDAY) == first
        assert set(by_author(saved(store, MONDAY))) == {1}
    assert gold.rename_generation is original_rename
    second = gold.publish(store, new, MONDAY, True, first, other)
    assert second["publication_id"] == 2
    assert set(by_author(saved(store, MONDAY))) == {2}
    assert set(by_author(gold.read_published(store, first))) == {1}


def test_rename_adds_the_server_name_missing_from_the_lake_root():
    """운영의 LAKE_DIR은 hdfs:///이다. FileContext는 서버 이름이 없는 경로를 거절한다."""
    lake = MagicMock()
    lake.hadoop.Path.side_effect = str
    lake.fs.makeQualified.side_effect = lambda path: path.replace("hdfs:///", "hdfs://tmi/")
    gold.rename_generation(lake, "hdfs:///mart/week/_pending-a", "hdfs:///mart/week/1")
    rename = lake.hadoop.FileContext.getFileContext.return_value.rename
    assert rename.call_args.args[:2] == (
        "hdfs://tmi/mart/week/_pending-a",
        "hdfs://tmi/mart/week/1",
    )


def test_historical_repair_recomputes_final_dependencies_in_calendar_order(monkeypatch):
    older = MONDAY - timedelta(weeks=1)
    newest = FUTURE + timedelta(weeks=1)
    states = {MONDAY: True, FUTURE: True, newest: False}
    seen = []

    class Store:
        def prune(self, *args):
            return []

    def build(_spark, _store, _engine, week, final):
        seen.append((week, final))
        return 1

    monkeypatch.setattr(job, "copy_actions", lambda *_: {SUNDAY: 0})
    monkeypatch.setattr(job, "published_weeks", lambda *_: list(states)[::-1])
    monkeypatch.setattr(
        job, "publication", lambda _store, day: {"is_final": states.get(day, False)}
    )
    monkeypatch.setattr(job, "build_week", build)
    served = []
    monkeypatch.setattr(job.serving, "publish_completed", lambda *args: served.append(args[2]))
    job.run_day(None, Store(), None, SUNDAY)
    assert seen == [(older, True), (MONDAY, True), (FUTURE, True), (newest, False)]
    assert len(served) == len(seen)


def test_expired_week_cannot_be_resurrected():
    expired = MONDAY - timedelta(weeks=53)
    with pytest.raises(ValueError, match="보존 기간"):
        job.build_week(None, None, None, expired, True)


def test_follower_sample_reads_the_same_sunday_and_excludes_the_cutoff(spark, store, quality_db):
    rows = [
        (2, 1, at(SUNDAY, 24) - timedelta(milliseconds=1)),
        (3, 1, at(SUNDAY, 24)),
        (4, 1, at(SUNDAY, 24) + timedelta(milliseconds=1)),
    ]
    store.write(spark.createDataFrame(rows, FOLLOWS), job.FOLLOWS, SUNDAY)
    expected = spark.createDataFrame([(1, 1), (2, 0)], "author_id BIGINT, follower_count BIGINT")
    assert job.follower_gap(store, expected, SUNDAY) == 0
    with quality_db.begin() as db:
        if quality_db.dialect.name == "mysql":
            db.execute(
                text(
                    "INSERT IGNORE INTO tmi.users (id, email, password_hash, handle) "
                    "VALUES (1, 'crg1@example.invalid', 'fixture', 'crg_week_1'), "
                    "(2, 'crg2@example.invalid', 'fixture', 'crg_week_2')"
                )
            )
        db.execute(
            text(
                "REPLACE INTO tmi.follows (follower_id, followee_id, created_at) VALUES (2, 1, :at)"
            ),
            {"at": rows[0][2].replace(tzinfo=None)},
        )
        current = text(
            "SELECT COUNT(*) FROM tmi.follows WHERE followee_id = 1 AND created_at < :end"
        )
        cut = {"end": at(SUNDAY, 24).replace(tzinfo=None)}  # DB는 naive UTC
        assert db.scalar(current, cut) == 1
        # 현재 DB 행이 주말 이후 재팔로우로 바뀌면 같은 시각 조건도 과거 관계를 복구할 수 없다.
        db.execute(
            text(
                "UPDATE tmi.follows SET created_at = :at WHERE follower_id = 2 AND followee_id = 1"
            ),
            {"at": rows[2][2].replace(tzinfo=None)},
        )
        assert db.scalar(current, cut) == 0
    assert job.follower_gap(store, expected, SUNDAY) == 0
    assert (
        job.follower_gap(store, expected.withColumn("follower_count", expected.author_id), SUNDAY)
        == 1
    )


@pytest.mark.parametrize(
    "schema",
    [FOLLOWS, "user_id BIGINT, target_user_id BIGINT, created_at TIMESTAMP"],
    ids=["followee_id", "target_user_id"],
)
def test_follower_count_and_sample_read_both_follow_column_names(spark, store, schema):
    """#429 전후의 팔로우 사본을 주말 팔로워와 DQ-CR04가 같은 이름으로 읽는다."""
    rows = [(2, 1, at(SUNDAY, 23)), (3, 1, at(SUNDAY, 24)), (1, 2, at(SUNDAY, 1))]
    store.write(spark.createDataFrame(rows, schema), job.FOLLOWS, SUNDAY)
    counted = job.followers(store, SUNDAY).collect()
    assert sorted((row.author_id, row["count"]) for row in counted) == [(1, 1), (2, 1)]
    expected = spark.createDataFrame([(1, 1), (2, 1)], "author_id BIGINT, follower_count BIGINT")
    assert job.follower_gap(store, expected, SUNDAY) == 0
    assert (
        job.follower_gap(store, expected.selectExpr("author_id", "0L AS follower_count"), SUNDAY)
        == 2
    )


def test_missing_member_snapshot_and_duplicate_keys_preserve_publication(
    spark, store, quality_db, monkeypatch, tmp_path
):
    seed_inputs(spark, store, tmp_path)
    for day in job.week_days(MONDAY):
        confirm_day(quality_db, day)
    single = spark.createDataFrame([base_row(1)], BASE_SCHEMA)

    def feed(frame):
        monkeypatch.setattr(
            job, "week", lambda *args: (frame, {"DQ-CR02": True, "DQ-CR03": {"ratio": 0.0}})
        )

    feed(single)
    job.build_week(spark, store, quality_db, MONDAY, False)
    original = gold.publication(store, MONDAY)
    feed(single.union(single))
    with pytest.raises(ValueError, match="DQ-CR01"):
        job.build_week(spark, store, quality_db, MONDAY, False)
    assert gold.publication(store, MONDAY) == original
    rules = read_quality(quality_db, MONDAY)
    assert rules["DQ-CR01"] == ("critical", "pass", 0.0)
    assert rules["DQ-CR04"] == ("warning", "fail", 1.0)
    for table in (job.USERS, job.CLEAN_EVENTS):
        store.fs.delete(store.hadoop.Path(store.path(table, SUNDAY) + "/_SUCCESS"), False)
        with pytest.raises(ValueError, match=table):
            job.build_week(spark, store, quality_db, MONDAY, False)
        assert gold.publication(store, MONDAY) == original
