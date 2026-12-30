"""작성자 Gold의 주간 저장, 확정 이력, 품질 검사를 검증한다."""

import json
import os
import shutil
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from time import perf_counter

import pytest
from sqlalchemy import create_engine, event, text
from sqlalchemy.exc import OperationalError

from tests.events import test_creator_weekly as phase3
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
from lake_daily import save_checks, status_of  # noqa: E402
from mart import build as build_daily  # noqa: E402

spark = phase3.spark
store = phase3.store

FUTURE = MONDAY + timedelta(weeks=1)
FACT_SUNDAY = FUTURE + timedelta(days=6)
MEMBERS = "user_id BIGINT, status STRING, is_virtual BOOLEAN, suspended_until TIMESTAMP"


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


def seed_inputs(spark, store, tmp_path):
    """3주 원천을 만들되 기록 없는 날은 같은 빈 Parquet를 복사한다."""
    older = MONDAY - timedelta(weeks=1)
    all_days = [older + timedelta(days=offset) for offset in range(21)]
    schemas = {f"clean/{name}": schema for name, schema in SCHEMAS.items()}
    schemas.update({job.ACTIONS: job.COPY[0], "clean/events": "event_id STRING"})
    for index, (table, schema) in enumerate(schemas.items()):
        empty = tmp_path / f"empty-{index}"
        spark.createDataFrame([], schema).write.parquet(empty.as_uri())
        for day in all_days:
            shutil.copytree(empty, Path(store.path(table, day).removeprefix("file://")))

    for sunday in (SUNDAY - timedelta(weeks=1), SUNDAY, FACT_SUNDAY):
        people = [(author, "active", author == 2, None) for author in range(1, 9)]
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
    store.write(
        spark.createDataFrame(exposed, SCHEMAS["post_exposures"]), "clean/post_exposures", SUNDAY
    )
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
    ]
    store.write(spark.createDataFrame(actions, job.COPY[0]), job.ACTIONS, SUNDAY)
    old_comment = [("comment.captured", 1100, 110, 1, at(SUNDAY))]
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


def test_monday_overwrites_provisional_with_final_and_uses_the_new_value(
    spark, store, quality_db, tmp_path, monkeypatch
):
    likes = seed_inputs(spark, store, tmp_path)
    with quality_db.begin() as db:
        if quality_db.dialect.name == "mysql":
            db.execute(
                text(
                    "INSERT IGNORE INTO tmi.users (id, email, password_hash, handle) "
                    "VALUES (2, 'crg2@example.invalid', 'disabled', 'crg_week_2'), "
                    "(4, 'crg4@example.invalid', 'disabled', 'crg_week_4')"
                )
            )
            db.execute(
                text(
                    "INSERT IGNORE INTO tmi.business_profiles (user_id, type, category) "
                    "VALUES (2, 'business', 'test')"
                )
            )
        # 1의 과거 팔로우가 DB에서 이미 사라진 상황. DQ-CR04만 경고한다.
        db.execute(
            text(
                "REPLACE INTO tmi.follows (follower_id, followee_id, created_at) VALUES (4, 2, :at)"
            ),
            {"at": at(MONDAY - timedelta(weeks=1))},
        )

    older = MONDAY - timedelta(weeks=1)
    start = perf_counter()
    made = job.run_day(spark, store, quality_db, SUNDAY)
    first_run = perf_counter() - start
    assert list(made) == [job.ACTIONS, f"{job.FACT}/dt={older}", f"{job.FACT}/dt={MONDAY}"]
    provisional = store.read(job.FACT, [MONDAY])
    before = by_author(provisional)
    assert set(before) == {1, 2, 6}
    assert {row["is_final"] for row in before.values()} == {False}
    assert before[1]["engagement_rate"] == Decimal("0.0200")
    assert before[1]["follower_count"] == before[1]["received_follow_count"] == 1
    assert before[1]["sanction_count"] == before[1]["hidden_post_count"] == 1
    assert before[2]["engagement_rate"] is None and before[2]["is_virtual"] is True
    assert before[2]["follower_count"] == 1 and before[2]["post_count"] == 1
    assert before[6]["lost_follower_count"] == 1 and before[6]["follower_count"] == 0
    types = dict(provisional.dtypes)
    assert types["dt"] == "date" and types["author_id"] == "bigint"
    assert types["engagement_rate"] == types["engagement_change_ratio"] == "decimal(7,4)"
    assert types["sanction_count"] == types["history_week_count"] == "int"
    assert types["is_suspended"] == types["is_virtual"] == types["is_final"] == "boolean"
    rules = read_quality(quality_db, MONDAY)
    assert rules["DQ-CR01"] == rules["DQ-CR02"] == ("critical", "pass", 0.0)
    assert rules["DQ-CR03"][:2] == ("warning", "fail")
    assert rules["DQ-CR03"][2] == pytest.approx(3 / 207)
    assert rules["DQ-CR04"] == ("warning", "fail", 1.0)
    build_daily(spark, store, SUNDAY, {777})
    daily = store.read("mart/post_daily", [SUNDAY])
    totals = daily.selectExpr("sum(exposures)", "sum(likes)", "sum(bookmarks)").first()
    assert tuple(totals) == (199, 4, 1)

    # 잠정 폴더에만 남아 있던 작성자가 확정 덮어쓰기 때 사라지는지 본다.
    rows = [row.asDict() for row in provisional.collect()]
    obsolete = rows[0] | {"author_id": 999}
    polluted = spark.createDataFrame([*rows, obsolete], provisional.schema)
    store.write(polluted.drop("dt"), job.FACT, MONDAY)
    # 실행 직전 일요일에 7일 늦게 도착한 활동을 lake_daily가 원래 파티션에 넣은 상태다.
    likes.append(("like", True, 3, 100, at(SUNDAY)))
    store.write(spark.createDataFrame(likes, SCHEMAS["reactions"]), "clean/reactions", SUNDAY)

    start = perf_counter()
    job.run_day(spark, store, quality_db, FACT_SUNDAY)
    final_run = perf_counter() - start
    confirmed = by_author(store.read(job.FACT, [MONDAY]))
    following = by_author(store.read(job.FACT, [FUTURE]))
    assert set(confirmed) == set(before)
    assert {row["is_final"] for row in confirmed.values()} == {True}
    assert confirmed[1]["engagement_rate"] == Decimal("0.0300")
    assert confirmed[1]["received_like_count"] == 2
    assert following[1]["engagement_rate"] == Decimal("0.0400")
    assert following[1]["engagement_up_streak_weeks"] == 1
    assert following[1]["history_week_count"] == 2
    assert following[1]["is_final"] is False

    start = perf_counter()
    job.run_day(spark, store, quality_db, FACT_SUNDAY)
    retry_run = perf_counter() - start
    assert by_author(store.read(job.FACT, [MONDAY])) == confirmed
    assert by_author(store.read(job.FACT, [FUTURE])) == following
    assert job.build_week(spark, store, quality_db, MONDAY, False) == 0
    assert by_author(store.read(job.FACT, [MONDAY])) == confirmed

    original_linked = job.linked
    monkeypatch.setattr(
        job, "linked", lambda *args: original_linked(*args).where("act <> 'bookmarks'")
    )
    with pytest.raises(ValueError, match="DQ-CR02"):
        job.build_week(spark, store, quality_db, MONDAY, True)
    assert read_quality(quality_db, MONDAY)["DQ-CR02"] == ("critical", "fail", 1.0)
    assert by_author(store.read(job.FACT, [MONDAY])) == confirmed
    print(
        f"잠정 {len(before)}행, 확정 {len(confirmed)}행, 다음 잠정 {len(following)}행, "
        f"반응률 {before[1]['engagement_rate']} → {confirmed[1]['engagement_rate']}, "
        f"DQ-CR03 {rules['DQ-CR03'][2]:.6f}, DQ-CR04 차이 {rules['DQ-CR04'][2]:g}명. "
        f"첫 월요일 {first_run:.2f}초, 둘째 월요일 {final_run:.2f}초, 재실행 {retry_run:.2f}초"
    )


def test_incomplete_or_failed_week_preserves_the_existing_folder(
    spark, store, quality_db, monkeypatch
):
    existing = spark.createDataFrame([(1,)], "author_id BIGINT")
    store.write(existing, job.FACT, MONDAY)
    monkeypatch.setattr(job, "week", lambda *args: pytest.fail("원천이 막혔는데 집계했습니다."))
    with pytest.raises(ValueError, match="clean/events"):
        job.build_week(spark, store, quality_db, MONDAY, True)
    for day in job.week_days(MONDAY):
        store.write(existing, "clean/events", day)
    with pytest.raises(ValueError, match="clean/users"):
        job.build_week(spark, store, quality_db, MONDAY, True)
    store.write(existing, job.USERS, SUNDAY)
    save_checks(quality_db, MONDAY, {"DQ-U03": 1})
    with pytest.raises(ValueError, match="lake_daily 중요 검사 실패"):
        job.build_week(spark, store, quality_db, MONDAY, True)
    assert store.read(job.FACT, [MONDAY]).first().author_id == 1
    save_checks(quality_db, MONDAY, {"DQ-U03": 0})

    def reached(*args):
        raise ValueError("집계 도달")

    monkeypatch.setattr(job, "week", reached)
    with pytest.raises(ValueError, match="집계 도달"):
        job.build_week(spark, store, quality_db, MONDAY, True)


def base_row(author, posts=1, exposures=100, reactions=5):
    counts = {name: 0 for name in job.COUNTS}
    counts.update(
        post_count=posts, received_exposure_count=exposures, received_like_count=reactions
    )
    return (MONDAY, author, *counts.values(), 0, 0, False, False)


BASE_SCHEMA = (
    "dt DATE, author_id BIGINT, "
    + ", ".join(f"{name} BIGINT" for name in job.COUNTS)
    + ", follower_count BIGINT, lost_follower_count BIGINT, "
    "is_suspended BOOLEAN, is_virtual BOOLEAN"
)


def test_rolling_metrics_use_calendar_weeks_and_final_rows(spark, store):
    current = spark.createDataFrame([base_row(1), base_row(2, exposures=99)], BASE_SCHEMA)
    for n in range(1, 9):
        day = MONDAY - timedelta(weeks=n)
        rows = [base_row(1, posts=int(n % 2 == 1), exposures=100 * n, reactions=2 * n)]
        if n in (1, 3, 4):
            rows.append(base_row(2))
        history = spark.createDataFrame(rows, BASE_SCHEMA).selectExpr(
            "*",
            "true AS is_final",
            "CAST(0.02 AS DECIMAL(7,4)) AS engagement_rate",
            "2 AS engagement_up_streak_weeks",
        )
        # 작성자 2의 잠정 이력이 롤링 값에 섞이지 않는지 확인한다.
        if n == 3:
            history = history.withColumn("is_final", history.author_id == 1)
        store.write(history.drop("dt"), job.FACT, day)
    found = by_author(job.growth(store, current, MONDAY, False))
    assert found[1]["engagement_change_ratio"] == Decimal("2.5000")
    assert found[1]["engagement_up_streak_weeks"] == 3
    assert found[1]["active_week_count_8w"] == 5
    assert found[1]["history_week_count"] == 8
    assert found[2]["engagement_change_ratio"] is None
    assert found[2]["engagement_up_streak_weeks"] == 0
    assert found[2]["active_week_count_8w"] == found[2]["history_week_count"] == 3


def test_critical_creator_checks_stop_write(spark, store, quality_db, monkeypatch):
    for day in job.week_days(MONDAY):
        store.write(spark.createDataFrame([(1,)], "id BIGINT"), "clean/events", day)
    store.write(spark.createDataFrame([(1,)], "id BIGINT"), job.USERS, SUNDAY)
    duplicate = spark.createDataFrame([base_row(1), base_row(1)], BASE_SCHEMA)
    monkeypatch.setattr(
        job, "week", lambda *args: (duplicate, {"DQ-CR02": True, "DQ-CR03": {"ratio": 0.0}})
    )
    with pytest.raises(ValueError, match="DQ-CR01"):
        job.build_week(spark, store, quality_db, MONDAY, True)
    assert not store.has(job.FACT, MONDAY)
    rules = read_quality(quality_db, MONDAY)
    assert rules["DQ-CR01"] == ("critical", "fail", 1.0)
    assert rules["DQ-CR02"] == ("critical", "pass", 0.0)

    @event.listens_for(quality_db, "before_cursor_execute")
    def fail_sample(_db, _cursor, statement, _params, _context, _many):
        if statement.startswith("SELECT followee_id, COUNT(*)"):
            raise OperationalError(statement, {}, RuntimeError("표본 조회 실패"))

    monkeypatch.setattr(
        job,
        "week",
        lambda *args: (duplicate.limit(1), {"DQ-CR02": True, "DQ-CR03": {"ratio": 0.0}}),
    )
    assert job.build_week(spark, store, quality_db, MONDAY, True) == 1
    assert read_quality(quality_db, MONDAY)["DQ-CR04"] == ("warning", "error", None)
