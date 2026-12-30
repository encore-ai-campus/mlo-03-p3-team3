"""격리된 회원 사본과 일별 팩트에 대한 회귀 시험."""

import shutil
import sqlite3
import sys
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import create_engine, event, text

sys.path.insert(0, str(Path(__file__).resolve().parents[4] / "data-pipelines/transforms"))
import member_retention as job  # noqa: E402
from lake import Lake  # noqa: E402

SUNDAY = date(2026, 12, 27)
SATURDAY = SUNDAY - timedelta(days=1)
AT = datetime(2026, 12, 27, 10)


def test_segments():
    db = sqlite3.connect(":memory:")
    db.execute("""CREATE TABLE daily_counts AS
        SELECT 1 user_id, 40 days_since_joined, 7 active_day_count_7d, 28 active_day_count_28d,
               true complete
        UNION ALL SELECT 2,40,2,14,true
        UNION ALL SELECT 3,40,2,15,true
        UNION ALL SELECT 4,40,0,0,true
        UNION ALL SELECT 5,6,0,0,true
        UNION ALL SELECT 6,40,0,0,false""")
    result = {i: segment for i, segment, _ in db.execute(job.SEGMENTS)}
    assert result == {1: "heavy", 2: "regular", 3: "cooling", 4: "dormant", 5: "new", 6: "regular"}


def test_churn():
    db = sqlite3.connect(":memory:")
    db.execute("""CREATE TABLE history(user_id,dt,is_virtual,status,is_active,
        active_day_count_28d,activity_change_ratio,days_since_joined,
        received_like_count,received_comment_count,received_follow_count,follow_count)""")
    for user in range(6):
        for day in range(1, 43):
            if user == 5 and day == 39:
                continue
            status = "active"
            if user == 3 and day == 34:
                status = "suspended"
            if user == 4 and day >= 30:
                status = "withdrawn"
            db.execute(
                "INSERT INTO history VALUES(?,?,?,?,?,?,?,?,1,1,1,1)",
                (
                    user,
                    day,
                    user == 2,
                    status,
                    day == 28 or (user == 1 and day == 42),
                    1,
                    None,
                    day,
                ),
            )
    rows = db.execute(job.TRAINING, {"cutoff": 28}).fetchall()
    assert sorted(rows) == [(i, 28, 1, None, 28, 28, 28, 28, 28, 1 - i) for i in (0, 1)]


@pytest.fixture(scope="module")
def spark():
    pytest.importorskip("pyspark")
    from pyspark.sql import SparkSession

    session = (
        SparkSession.builder.master("local[2]")
        .appName("test-member-retention")
        .config("spark.ui.enabled", "false")
        .config("spark.sql.shuffle.partitions", "2")
        .config("spark.sql.session.timeZone", "UTC")
        .getOrCreate()
    )
    session.sparkContext.setLogLevel("ERROR")
    yield session
    session.stop()


@pytest.fixture
def store(spark, tmp_path):
    return Lake(spark, (tmp_path / "lake").as_uri())


@pytest.fixture
def users_db():
    cutoff = datetime(2026, 12, 27, 15)
    db = create_engine("sqlite://", connect_args={"detect_types": sqlite3.PARSE_DECLTYPES})

    @event.listens_for(db, "connect")
    def attach(connection, _record):
        connection.execute("ATTACH DATABASE ':memory:' AS tmi")

    with db.begin() as connection:
        connection.execute(
            text(
                "CREATE TABLE tmi.users (id BIGINT PRIMARY KEY, role TEXT, status TEXT, "
                "created_at TIMESTAMP, suspended_until TIMESTAMP NULL)"
            )
        )
        connection.execute(
            text("INSERT INTO tmi.users VALUES (:id, :role, :status, :joined, :until)"),
            [
                {"id": n, "role": role, "status": status, "joined": joined, "until": until}
                for n, role, status, joined, until in [
                    (1, "member", "suspended", datetime(2026, 12, 26, 15), None),
                    (2, "member", "suspended", AT, cutoff + timedelta(milliseconds=123)),
                    (3, "member", "suspended", AT, cutoff),
                    (4, "member", "suspended", AT, cutoff - timedelta(seconds=1)),
                    (5, "member", "withdrawn", AT, None),
                    (6, "operator", "active", AT, None),
                    (7, "member", "active", cutoff, None),
                ]
            ],
        )
    yield db
    db.dispose()


def test_sunday_snapshot_is_ready_with_kst_join_date_and_nullable_suspension(store, users_db):
    import creator_weekly

    def virtual(day, ids):
        store.write(store.spark.createDataFrame(ids, "user_id BIGINT"), job.VIRTUAL_MEMBERS, day)

    virtual(SATURDAY, [(1,)])
    virtual(SUNDAY, [(2,), (2,)])
    job.snapshot(store, users_db, SUNDAY)
    assert store.has("clean/users", SUNDAY)
    assert store.has("raw/db_users", SUNDAY)
    assert not store.has("clean/members_db", SUNDAY)
    assert not store.has("raw/members_db", SUNDAY)
    raw = store.read("raw/db_users", [SUNDAY])
    assert dict(raw.dtypes) == {
        "id": "bigint",
        "role": "string",
        "status": "string",
        "created_at": "timestamp",
        "suspended_until": "timestamp",
        "dt": "date",
    }
    assert {row.id for row in raw.collect()} == {1, 2, 3, 4, 5, 6}
    users = store.read("clean/users", [SUNDAY])
    assert dict(users.dtypes) == {
        "user_id": "bigint",
        "status": "string",
        "joined_date": "date",
        "is_virtual": "boolean",
        "suspended_until": "timestamp",
        "dt": "date",
    }
    assert users.schema["suspended_until"].nullable
    rows = {
        row.user_id: row
        for row in users.selectExpr(
            "*", "date_format(suspended_until, 'yyyy-MM-dd HH:mm:ss.SSS') AS expires_utc"
        ).collect()
    }
    assert set(rows) == {1, 2, 3, 4, 5} and rows[5].status == "withdrawn"
    assert rows[1].joined_date == SUNDAY and rows[1].is_virtual is False
    assert rows[1].suspended_until is None and rows[2].is_virtual is True
    assert rows[2].expires_utc == "2026-12-27 15:00:00.123"
    assert {
        row.author_id: row.is_suspended for row in creator_weekly.members(store, SUNDAY).collect()
    } == {1: True, 2: True, 3: False, 4: False, 5: False}
    # 완료된 사본에는 재실행 시점의 DB 상태나 명단을 덮지 않는다.
    job.snapshot(store, None, SUNDAY)


def test_missing_virtual_list_leaves_is_virtual_null_without_failing(store, users_db):
    job.snapshot(store, users_db, SUNDAY)
    users = store.read("clean/users", [SUNDAY])
    assert store.has("clean/users", SUNDAY) and dict(users.dtypes)["is_virtual"] == "boolean"
    assert {row.user_id: row.is_virtual for row in users.collect()} == dict.fromkeys(
        (1, 2, 3, 4, 5)
    )


def test_snapshot_without_expiry_grant_keeps_suspension_undetermined(store, users_db):
    import creator_weekly

    @event.listens_for(users_db, "do_execute")
    def deny(_cursor, statement, _parameters, _context):
        if "suspended_until" in statement:
            raise sqlite3.OperationalError(job.COLUMN_DENIED, "SELECT command denied")

    store.write(store.spark.createDataFrame([(2,)], "user_id BIGINT"), job.VIRTUAL_MEMBERS, SUNDAY)
    job.snapshot(store, users_db, SUNDAY)
    assert "suspended_until" not in store.read("raw/db_users", [SUNDAY]).columns
    assert "suspended_until" not in store.read("clean/users", [SUNDAY]).columns
    assert {
        row.author_id: row.is_suspended for row in creator_weekly.members(store, SUNDAY).collect()
    } == {1: None, 2: None, 3: None, 4: None, 5: False}


def test_snapshot_raises_other_database_errors(store, users_db):
    from sqlalchemy.exc import DBAPIError

    @event.listens_for(users_db, "do_execute")
    def fail(_cursor, _statement, _parameters, _context):
        raise sqlite3.OperationalError(1146, "Table doesn't exist")

    with pytest.raises(DBAPIError):
        job.snapshot(store, users_db, SUNDAY)
    assert not store.has("raw/db_users", SUNDAY)


def test_member_retention_is_scheduled_between_daily_inputs_and_readers():
    root = Path(__file__).resolve().parents[4]
    install = (root / "infra/jenkins/install_spark.sh").read_text(encoding="utf-8")
    assert "member_retention" in install.split("batches=(")[1].split(")")[0].split()
    timer = (root / "infra/systemd/tmi-spark-batch@member_retention.timer").read_text("utf-8")
    assert "OnCalendar=*-*-* 06:14:00 Asia/Seoul" in timer


def test_migrated_history_does_not_treat_missing_expiry_as_indefinite(store, monkeypatch, tmp_path):
    import creator_weekly

    with pytest.raises(ValueError, match="raw/db_users 2026-12-26"):
        job.snapshot(store, None, SATURDAY, allow_live=False)
    spark = store.spark
    old_raw = spark.createDataFrame(
        [(2, "member", "suspended", datetime(2026, 12, 25, 15, tzinfo=UTC))],
        "user_id BIGINT, role STRING, status STRING, created_at TIMESTAMP",
    )
    store.write(old_raw, "raw/members_db", SATURDAY)
    root = tmp_path / "lake"
    shutil.copytree(
        root / "raw/members_db" / f"dt={SATURDAY}", root / "raw/db_users" / f"dt={SATURDAY}"
    )
    virtual = tmp_path / "old-virtual"
    spark.createDataFrame([(2,)], "user_id BIGINT").write.parquet(str(virtual))
    monkeypatch.setenv("VIRTUAL_MEMBERS_PATH", str(virtual))
    job.snapshot(store, None, SATURDAY, allow_live=False)
    assert store.has("raw/members_db", SATURDAY) and store.has("clean/users", SATURDAY)
    users = store.read("clean/users", [SATURDAY])
    assert "suspended_until" not in users.columns
    assert users.select("user_id", "joined_date", "is_virtual").first() == (2, SATURDAY, True)
    assert creator_weekly.members(store, SATURDAY).first().is_suspended is None

    # 이미 만든 실버 사본만 남은 날도 DB 없이 전환할 수 있다.
    store.write(users.drop("dt"), "clean/members_db", SATURDAY - timedelta(days=1))
    legacy_day = SATURDAY - timedelta(days=1)
    shutil.copytree(
        root / "clean/members_db" / f"dt={legacy_day}", root / "clean/users" / f"dt={legacy_day}"
    )
    job.snapshot(store, None, legacy_day, allow_live=False)
    assert store.read(job.MEMBERS, [legacy_day]).first().is_virtual is True


@pytest.fixture
def fact_inputs(store, monkeypatch):
    from members_daily import Store

    spark = store.spark
    dau = store.path("clean/member_days")
    monkeypatch.setenv("MEMBER_DAYS_DIR", dau)
    Store(spark, dau).write(SUNDAY, spark.createDataFrame([(2,)], "user_id BIGINT"))

    def save(table, rows, schema):
        store.write(spark.createDataFrame(rows, schema), table, SUNDAY)

    save(
        job.MEMBERS,
        [(n, "active", SATURDAY, n == 2) for n in (1, 2, 3)],
        "user_id BIGINT, status STRING, joined_date DATE, is_virtual BOOLEAN",
    )
    save("clean/posts", [(8, 1), (9, 1), (10, 2)], "post_id BIGINT, author_id BIGINT")
    save(
        "clean/reactions",
        [
            ("like", True, 1, 8, AT),
            ("like", True, 1, 8, AT),
            ("like", True, 2, 8, AT),
            ("like", True, 2, 9, AT),
            ("like", True, 1, 10, AT),
            ("like", False, 3, 8, AT),
            ("bookmark", True, 1, 8, AT),
            ("bookmark", True, 1, 8, AT),
            ("bookmark", True, 2, 8, AT),
            ("bookmark", True, 2, 8, AT),
            ("bookmark", False, 3, 8, AT),
        ],
        "reaction_type STRING, is_added BOOLEAN, user_id BIGINT, post_id BIGINT, "
        "occurred_at TIMESTAMP",
    )
    save(
        "clean/comment_changes",
        [
            ("comment.created", 1, 8, AT),
            ("comment.created", 2, 8, AT),
            ("comment.captured", 3, 8, AT),
        ],
        "event_type STRING, author_id BIGINT, post_id BIGINT, occurred_at TIMESTAMP",
    )
    save(
        "clean/relations",
        [
            ("follow", True, 2, 1, AT),
            ("follow", False, 3, 1, AT),
            ("block", True, 3, 1, AT),
        ],
        "relation_type STRING, is_added BOOLEAN, user_id BIGINT, target_user_id BIGINT, "
        "occurred_at TIMESTAMP",
    )
    save(
        "mart/user_daily",
        [(2, 7, 5, 4, 3, 2, 1, 1)],
        "user_id BIGINT, exposures BIGINT, views BIGINT, searches BIGINT, "
        "likes BIGINT, comments BIGINT, posts BIGINT, follows BIGINT",
    )
    save("mart/session", [(2,), (2,)], "user_id BIGINT")
    return store


def test_member_fact_receives_shared_counts_and_matches_grw_d2(fact_inputs):
    store = fact_inputs
    store.spark.catalog.dropTempView("authors")
    job.build(store, SUNDAY, SUNDAY)
    fact = store.read(job.FACT, [SUNDAY])
    rows = {row.user_id: row for row in fact.collect()}
    assert set(rows) == {1, 2, 3}
    received = [f"received_{kind}_count" for kind in ("like", "bookmark", "comment", "follow")]
    assert all(dict(fact.dtypes)[column] == "bigint" for column in received)
    assert {n: tuple(row[col] for col in received) for n, row in rows.items()} == {
        1: (2, 1, 1, 1),
        2: (1, 0, 0, 0),
        3: (0, 0, 0, 0),
    }
    # #430의 같은 입력은 자기 좋아요 2건과 자기 댓글 1건을 포함했고 북마크를 저장하지 않았다.
    before = {1: (4, 2, 1), 2: (1, 0, 0), 3: (0, 0, 0)}
    for n, (likes, comments, follows) in before.items():
        assert (likes - rows[n].received_like_count, comments - rows[n].received_comment_count) == (
            (2, 1) if n == 1 else (0, 0)
        )
        assert rows[n].received_follow_count == follows
    assert rows[2].is_virtual and rows[2].is_active and rows[2].session_count == 2
    assert rows[2].exposure_count == 7 and rows[2].days_since_joined == 1
    assert not rows[3].is_active and rows[3].session_count == 0
    posts = store.read("clean/posts", [SUNDAY])
    reactions = store.read("clean/reactions", [SUNDAY]).join(posts, "post_id")
    counts = (
        reactions.where("is_added AND user_id != author_id")
        .select("reaction_type", "user_id", "post_id")
        .distinct()
        .groupBy("reaction_type")
        .count()
    )
    assert {row.reaction_type: row["count"] for row in counts.collect()} == {
        kind: sum(row[f"received_{kind}_count"] for row in rows.values())
        for kind in ("like", "bookmark")
    }


def test_fact_waits_for_same_day_post_copy(store):
    with pytest.raises(ValueError, match="clean/posts 2026-12-27"):
        job.build(store, SUNDAY, SUNDAY)
