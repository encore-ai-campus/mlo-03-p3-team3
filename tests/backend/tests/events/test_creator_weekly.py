"""작성자 주간 배치(transforms/creator_weekly.py)의 제재 기록 사본.

실제로 사본을 뜨는 시험은 pyspark 3.5.8과 Java 17이 있을 때만 돈다. CI에는 없어 건너뛴다.
"""

import json
import re
import sys
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import create_engine, event, text

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "data-pipelines/transforms"))
import creator_weekly as job  # noqa: E402
import lake  # noqa: E402
from daily import bounds  # noqa: E402

DAY = date(2026, 12, 27)  # 일요일
INSTALL = (ROOT / "database/schema/install.sql").read_text(encoding="utf-8")


def columns(table: str) -> list[str]:
    body = INSTALL[INSTALL.index(f"CREATE TABLE `{table}`") :]
    return re.findall(r"^    `(\w+)`", body[: body.index("PRIMARY KEY")], re.M)


def kst(day: date, hour: float) -> str:
    return str(bounds(day)[0].replace(tzinfo=None) + timedelta(hours=hour))


@pytest.fixture
def db(tmp_path):
    """설치 SQL과 열이 같은 DB. 없는 열을 읽으면 여기서 실패한다."""
    engine = create_engine("sqlite://")

    @event.listens_for(engine, "connect")
    def attach(connection, _record):
        path = (tmp_path / "tmi_admin").as_posix()
        connection.execute(f"ATTACH DATABASE '{path}.db' AS tmi_admin")

    listed = ", ".join(columns("moderation_actions"))
    with engine.begin() as connection:
        connection.execute(text(f"CREATE TABLE tmi_admin.moderation_actions ({listed})"))
    yield engine
    engine.dispose()


def act(db, number: int, at: str, kind: str = "hide", target: str = "post") -> None:
    with db.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO tmi_admin.moderation_actions (id, action_type, target_type, "
                "target_id, reason, operator_id, idempotency_key, created_at) "
                "VALUES (:id, :kind, :target, 5, '욕설', 1, :key, :at)"
            ),
            {"id": number, "kind": kind, "target": target, "key": f"k{number}", "at": at},
        )


def test_only_the_columns_the_report_needs_are_read():
    schema, query = job.COPY
    names = [column.split()[0] for column in schema.split(", ")]
    assert names == ["id", "action_type", "target_type", "target_id", "created_at"]
    assert set(names) <= set(columns("moderation_actions"))
    assert not re.search(r"reason|operator|idempotency|expires|incident", query)


def test_the_copy_is_registered_to_this_job():
    tables = json.loads((ROOT / "contracts/lake/tables.json").read_text(encoding="utf-8"))
    table = tables["raw.db_moderation_actions"]
    assert (table["job"], table["status"], table["key"]) == (job.JOB, "built", ["id"])
    assert job.ACTIONS == "raw/db_moderation_actions"


# ---- Spark ----


@pytest.fixture(scope="module")
def spark():
    pytest.importorskip("pyspark")
    made = job.session("test-creator-weekly")
    made.sparkContext.setLogLevel("ERROR")
    yield made
    made.stop()


@pytest.fixture
def store(spark, tmp_path) -> lake.Lake:
    return lake.Lake(spark, (tmp_path / "lake").as_uri())


def ids(store, day: date) -> set[int]:
    return {row.id for row in store.read(job.ACTIONS, [day]).collect()}


def test_each_action_is_in_the_korean_day_it_was_taken(spark, store, db):
    act(db, 1, kst(DAY, 0))  # 일요일 00:00 KST
    act(db, 2, kst(DAY, 23.99), kind="suspend", target="user")
    act(db, 3, kst(DAY, 24))  # 월요일 00:00 KST는 다음 날
    act(db, 4, kst(DAY - timedelta(days=6), 12), kind="warn", target="comment")

    assert job.copy_actions(spark, store, db, job.week_days(DAY - timedelta(days=6)))[DAY] == 2
    assert ids(store, DAY) == {1, 2}
    assert ids(store, DAY - timedelta(days=6)) == {4}
    for n in range(1, 6):  # 조치가 없는 날도 빈 사본이 있어 다 뜬 것을 안다
        assert store.has(job.ACTIONS, DAY - timedelta(days=n))
    row = store.read(job.ACTIONS, [DAY]).where("id = 2").first().asDict()
    assert (row["action_type"], row["target_type"], row["target_id"]) == ("suspend", "user", 5)
    # collect()는 실행 기기의 시간대로 naive 값을 돌려준다.
    assert row["created_at"].astimezone(UTC) == datetime(2026, 12, 27, 14, 59, 24, tzinfo=UTC)
    assert not {"reason", "operator_id", "idempotency_key"} & set(row)


def test_a_finished_day_never_changes_and_a_missed_day_is_filled(spark, store, db):
    act(db, 1, kst(DAY - timedelta(days=1), 9))
    assert job.run_day(spark, store, db, DAY - timedelta(days=1)) == {job.ACTIONS: 1}
    assert not store.has(job.FACT, DAY - timedelta(days=6))
    act(db, 2, kst(DAY - timedelta(days=1), 10))  # 이미 뜬 날에 늦게 들어온 행
    act(db, 3, kst(DAY, 9))

    assert job.copy_actions(spark, store, db, [DAY - timedelta(days=1), DAY])[DAY] == 1
    assert ids(store, DAY - timedelta(days=1)) == {1}
    assert ids(store, DAY) == {3}


# ---- Phase 3: 작성자 붙이기와 받은 반응 공용 함수 ----

MONDAY = date(2026, 12, 21)
SUNDAY = MONDAY + timedelta(days=6)
FAKE = 9_000_000_001
# clean 표마다 이 시험이 쓰는 열. lake_daily가 만드는 표의 일부 열만 둔다.
SCHEMAS = {
    "post_exposures": "user_id BIGINT, session_id STRING, post_id BIGINT, surface STRING, "
    "occurred_at TIMESTAMP",
    "post_views": "user_id BIGINT, session_id STRING, post_id BIGINT, occurred_at TIMESTAMP",
    "video_watches": "user_id BIGINT, session_id STRING, post_id BIGINT, surface STRING, "
    "occurred_at TIMESTAMP",
    "searches": "user_id BIGINT, occurred_at TIMESTAMP",
    "reactions": "reaction_type STRING, is_added BOOLEAN, user_id BIGINT, post_id BIGINT, "
    "occurred_at TIMESTAMP",
    "relations": "relation_type STRING, is_added BOOLEAN, user_id BIGINT, target_user_id BIGINT, "
    "occurred_at TIMESTAMP",
    "post_changes": "event_type STRING, post_id BIGINT, author_id BIGINT, occurred_at TIMESTAMP",
    "comment_changes": "event_type STRING, comment_id BIGINT, post_id BIGINT, author_id BIGINT, "
    "occurred_at TIMESTAMP",
}
USERS = "user_id BIGINT, status STRING, is_virtual BOOLEAN"
POSTS = "post_id BIGINT, author_id BIGINT, post_status STRING"
FOLLOWS = "follower_id BIGINT, followee_id BIGINT, created_at TIMESTAMP"


def at(day: date, hour: float = 12) -> datetime:
    """한국 시간 그날 hour시. 시간대가 없으면 Spark가 실행 기기의 시간대로 읽는다."""
    return bounds(day)[0] + timedelta(hours=hour)


class Week:
    """한 주의 clean 폴더를 만든다. 넣지 않은 날과 표도 빈 폴더로 둬 다 쓴 날로 보인다."""

    def __init__(self, spark, store):
        self.spark, self.store = spark, store
        self.rows: dict[tuple[str, date], list] = {}

    def add(self, table: str, day: date, *rows) -> "Week":
        self.rows.setdefault((table, day), []).extend(rows)
        return self

    def save(self, days=None, users=True) -> None:
        for table, schema in SCHEMAS.items():
            for day in days or job.week_days(MONDAY):
                rows = self.rows.get((table, day), [])
                frame = self.spark.createDataFrame(rows, schema)
                self.store.write(frame, f"clean/{table}", day)
        for day in job.week_days(MONDAY):
            rows = self.rows.get(("actions", day), [])
            frame = self.spark.createDataFrame(rows, job.COPY[0])
            self.store.write(frame, job.ACTIONS, day)
        for table, schema in (("posts", POSTS), ("follows", FOLLOWS), ("users", USERS)):
            for (name, day), rows in self.rows.items():
                if name == table and (users or table != "users"):
                    self.store.write(self.spark.createDataFrame(rows, schema), f"clean/{name}", day)


def sample(spark, store, users=True, previous=True) -> Week:
    """작성자 1(회원), 2(가상 회원), 운영자 9. 시청자 3, 4. 글 100·101(1, 101은 지움), 200(2),
    300(1의 광고 글), 900(9). 777은 사본에 없는 글."""
    tue, wed = MONDAY + timedelta(days=1), MONDAY + timedelta(days=2)
    w = Week(spark, store)
    members = [(n, "active", n == 2) for n in (1, 2, 3, 4, 5, 6, 7)]
    w.add("users", SUNDAY, *members)
    w.add("users", SUNDAY - timedelta(days=7), *members)
    posts = [(100, 1, "active"), (101, 1, "deleted"), (200, 2, "active"), (300, 1, "ad")]
    w.add("posts", SUNDAY, *posts, (900, 9, "active"))
    feed = "home_latest"
    w.add(
        "post_exposures",
        tue,
        (3, "s3", 100, feed, at(tue)),
        (3, "s3", 100, feed, at(tue, 13)),
        (4, "s4", 200, "home_recommended", at(tue)),
        (None, "guest", 100, feed, at(tue)),  # 비회원
        (3, "s3", 100, "post_detail", at(tue)),  # 피드가 아닌 곳
        (1, "s1", 100, feed, at(tue)),  # 자기 글
        (3, "s3", 300, feed, at(tue)),  # 광고 글
        (3, "s3", 900, feed, at(tue)),  # 운영자 글
        (3, "s3", 777, feed, at(tue)),  # 작성자를 못 찾음
        (FAKE, "feed0257-x", 100, feed, at(tue)),  # 시험 회원(acts()가 이미 뺌)
    )
    w.add("post_views", wed, (4, "s4", 101, at(wed)))  # 지운 글도 그 주에 받은 것은 셈
    w.add(
        "reactions",
        wed,
        ("like", True, 3, 100, at(wed, 1)),
        ("like", False, 3, 100, at(wed, 2)),
        ("like", True, 3, 100, at(wed, 3)),  # 껐다 다시 켬: 한 쌍
        ("like", True, 1, 100, at(wed)),  # 자기 글
        ("like", True, 4, 200, at(wed)),
        ("like", True, 3, 300, at(wed)),  # 광고 글
        ("bookmark", True, 4, 100, at(wed)),
    )
    w.add(
        "comment_changes",
        wed,
        ("comment.created", 5000, 100, 3, at(wed)),
        ("comment.created", 5001, 100, 1, at(wed)),  # 자기 글
        ("comment.captured", 4000, 100, 3, at(wed)),  # 처음 옮긴 댓글
    )
    w.add(
        "relations",
        tue,
        ("follow", True, 3, 1, at(tue)),
        ("follow", True, 4, 1, at(tue)),
        ("follow", False, 4, 1, at(tue, 14)),  # 같은 주에 끊음
        ("follow", True, 4, 2, at(tue)),
    )
    w.add(
        "post_changes",
        tue,
        ("post.created", 100, 1, at(tue)),
        ("post.created", 200, 2, at(tue)),
        ("post.hidden", 101, 1, at(tue)),
    )
    w.add(
        "actions",
        wed,
        (1, "warn", "user", 1, at(wed)),
        (2, "hide", "post", 200, at(wed)),
        (3, "warn", "comment", 5000, at(wed)),
        (4, "restore", "post", 100, at(wed)),  # 제재가 아님
        (5, "hide", "post", 7777, at(wed)),  # 작성자를 못 찾음
    )
    before = [(5, 1, at(MONDAY - timedelta(days=30))), (6, 1, at(MONDAY - timedelta(days=30)))]
    if previous:
        w.add("follows", SUNDAY - timedelta(days=7), *before)
    w.add(
        "follows",
        SUNDAY,
        (5, 1, before[0][2]),  # 6은 끊음
        (3, 1, at(tue)),
        (4, 2, at(tue)),
        (7, 1, at(SUNDAY, 26)),  # 월요일 02:00(사본 전)에 맺음: 이번 주 수에 넣지 않음
    )
    w.save(users=users)
    return w


def by_author(frame) -> dict[int, dict]:
    return {row.author_id: row.asDict() for row in frame.collect()}


def test_week_attaches_activity_to_authors_and_excludes_the_agreed_cases(spark, store):
    sample(spark, store)
    frame, quality = job.week(spark, store, MONDAY)
    found = by_author(frame)

    assert set(found) == {1, 2, 3}  # 운영자 9는 없음, 3은 댓글 제재만
    one = found[1]
    assert (one["post_count"], one["hidden_post_count"]) == (1, 1)
    assert (one["received_exposure_count"], one["received_view_count"]) == (2, 1)
    assert one["viewer_count"] == 2  # 3, 4
    assert (one["received_like_count"], one["received_bookmark_count"]) == (1, 1)
    assert (one["received_comment_count"], one["received_follow_count"]) == (1, 2)
    assert (one["follower_count"], one["lost_follower_count"]) == (2, 2)  # 6과 4가 끊음
    assert one["sanction_count"] == 1
    assert (one["is_virtual"], one["is_suspended"]) == (False, False)
    two = found[2]
    assert (two["received_exposure_count"], two["received_like_count"]) == (1, 1)
    assert (two["follower_count"], two["lost_follower_count"], two["sanction_count"]) == (1, 0, 1)
    assert two["is_virtual"] is True  # 가상 회원도 거르지 않음
    assert found[3]["sanction_count"] == 1 and found[3]["received_exposure_count"] == 0

    exposures = quality["acts"]["exposures"]
    assert exposures == {
        "total": 9,
        "ad_post": 1,
        "guest": 1,
        "kept": 3,
        "not_feed": 1,
        "operator": 1,
        "self": 1,
        "unknown_author": 1,
    }
    # 품질 기록은 쌍으로 묶기 전 이벤트 수다(3이 100에 두 번 켬 + 4가 200).
    assert quality["received"]["like"] == {"ad_post": 1, "kept": 3, "self": 1}
    assert quality["received"]["comment"] == {"kept": 1, "self": 1}
    assert quality["sanctions"] == {"matched": 3, "unmatched": 1}
    assert quality["DQ-CR02"] is True
    assert quality["DQ-CR03"]["unmatched"] == 1
    assert quality["DQ-CR03"]["passed"] is False  # 1/20 = 5%로 기준 1%를 넘음


def test_week_is_the_same_when_run_again(spark, store):
    sample(spark, store)
    first, quality = job.week(spark, store, MONDAY)
    again, repeated = job.week(spark, store, MONDAY)
    assert sorted(first.collect()) == sorted(again.collect())
    assert quality == repeated


def test_a_late_record_rebuilt_into_its_day_is_counted_on_the_next_run(spark, store):
    w = sample(spark, store)
    before = by_author(job.week(spark, store, MONDAY)[0])[2]["received_exposure_count"]
    thu = MONDAY + timedelta(days=3)
    # lake_daily가 7일 안에 늦게 온 기록으로 목요일 폴더를 통째로 다시 만든 경우
    w.add("post_exposures", thu, (3, "s3", 200, "home_following", at(thu)))
    w.save(days=[thu])
    after = by_author(job.week(spark, store, MONDAY)[0])[2]
    assert after["received_exposure_count"] == before + 1
    assert after["viewer_count"] == 2


def test_the_first_week_without_a_previous_snapshot_has_no_lost_followers(spark, store):
    sample(spark, store, previous=False)
    found = by_author(job.week(spark, store, MONDAY)[0])
    assert found[1]["follower_count"] == 2
    assert found[1]["lost_follower_count"] is None


def test_a_week_without_the_sunday_member_copy_stops(spark, store):
    """회원 사본이 없으면 운영자를 가릴 수 없으므로 세지 않는다(리뷰 1)."""
    sample(spark, store, users=False)
    with pytest.raises(ValueError, match="clean/users 2026-12-27"):
        job.week(spark, store, MONDAY)


def test_operators_are_excluded_and_members_stay_with_the_member_copy(spark, store):
    sample(spark, store)
    frame, quality = job.week(spark, store, MONDAY)
    found = by_author(frame)
    assert 9 not in found  # 운영자 9의 글 900이 받은 노출
    assert {1, 2} <= set(found)  # 일반 회원과 가상 회원은 남음
    assert quality["acts"]["exposures"]["operator"] == 1


def suspensions(spark, store, rows, schema=USERS + ", suspended_until TIMESTAMP"):
    store.write(spark.createDataFrame(rows, schema), "clean/users", SUNDAY)
    return by_author(job.week(spark, store, MONDAY)[0])


def test_only_suspensions_still_valid_at_the_week_end_count(spark, store):
    """정지가 끝나도 status는 suspended로 남는다. 일요일 24:00에 유효한 정지만 센다(리뷰 2)."""
    sample(spark, store)
    end = at(SUNDAY, 24)
    found = suspensions(
        spark,
        store,
        [
            (1, "suspended", False, end + timedelta(seconds=1)),  # 주말 뒤까지 정지
            (2, "suspended", True, end),  # 정확히 주말에 끝남: 정지 아님
            (3, "suspended", False, None),  # 만료 없는 정지
            *((n, "active", False, None) for n in (4, 5, 6, 7)),
        ],
    )
    assert (found[1]["is_suspended"], found[2]["is_suspended"]) == (True, False)
    assert found[3]["is_suspended"] is True


def test_a_suspension_without_an_expiry_column_is_unknown(spark, store):
    """지금 회원 사본에는 만료 시각이 없다. 정지 상태면 판정할 수 없어 NULL이다."""
    sample(spark, store)
    rows = [(1, "suspended", False), *((n, "active", n == 2) for n in (2, 3, 4, 5, 6, 7))]
    found = suspensions(spark, store, rows, USERS)
    assert found[1]["is_suspended"] is None
    assert found[2]["is_suspended"] is False


def test_a_week_must_start_on_monday(spark, store):
    """화요일부터 7일을 읽으면 두 달력 주가 섞여 같은 (dt, author_id)가 생긴다(리뷰 3)."""
    sample(spark, store)
    with pytest.raises(ValueError, match="월요일"):
        job.week(spark, store, MONDAY + timedelta(days=1))
    frame = job.week(spark, store, MONDAY)[0]
    assert frame.count() == frame.select("dt", "author_id").distinct().count()


def test_a_week_with_a_missing_source_is_not_counted(spark, store):
    sample(spark, store)
    store.fs.delete(store.hadoop.Path(store.path("clean/post_views", MONDAY) + "/_SUCCESS"), False)
    with pytest.raises(ValueError, match="clean/post_views 2026-12-21"):
        job.week(spark, store, MONDAY)


class TestReceived:
    """mart.received(): fact_member_day와 fact_creator_week가 함께 쓰는 받은 반응 계산."""

    def test_pairs_are_unique_within_the_grain(self, spark, store):
        import mart

        mon, tue = MONDAY, MONDAY + timedelta(days=1)
        w = sample(spark, store)
        w.add("reactions", mon, ("like", True, 4, 100, at(mon)))
        w.add("reactions", tue, ("like", True, 4, 100, at(tue)))  # 다음 날 같은 쌍
        w.save(days=[mon, tue])
        posts = store.read("clean/posts", [SUNDAY])
        days = job.week_days(MONDAY)
        daily = mart.received(store, days, posts, "day").where("user_id = 1")
        weekly = mart.received(store, days, posts, "week").where("user_id = 1")
        # 수요일은 (3, 100)과 광고 글 (3, 300). 광고 글은 부르는 쪽이 거른다.
        assert {row.dt: row.received_like_count for row in daily.collect()} == {
            mon: 1,
            tue: 1,
            MONDAY + timedelta(days=2): 2,
        }
        assert [(row.dt, row.received_like_count) for row in weekly.collect()] == [(MONDAY, 3)]

    def test_columns_match_fact_member_day(self, spark, store):
        import mart

        sample(spark, store)
        frame = mart.received(store, [MONDAY], store.read("clean/posts", [SUNDAY]))
        assert frame.columns == [
            "dt",
            "user_id",
            "received_like_count",
            "received_bookmark_count",
            "received_comment_count",
            "received_follow_count",
        ]

    def test_a_year_end_week_is_one_key(self, spark, store):
        """연말 주(2026-12-28~2027-01-03)도 dt가 월요일 하나다(리뷰 3)."""
        import mart

        monday = date(2026, 12, 28)
        days = job.week_days(monday)
        for day in days:
            rows = [("like", True, 3, 100, at(day))] if day in (monday, days[-1]) else []
            rows += [("like", True, 4, 100, at(day))] if day == days[-1] else []
            store.write(spark.createDataFrame(rows, SCHEMAS["reactions"]), "clean/reactions", day)
            for table in ("comment_changes", "relations"):
                store.write(spark.createDataFrame([], SCHEMAS[table]), f"clean/{table}", day)
        posts = spark.createDataFrame([(100, 1, "active")], POSTS)
        weekly = mart.received(store, days, posts, "week").collect()
        assert [(row.dt, row.user_id, row.received_like_count) for row in weekly] == [
            (monday, 1, 2)
        ]

    def test_it_drops_into_fact_member_day_with_bigint_columns_and_zeros(self, spark, store):
        """요청서 5의 일별 팩트처럼 회원 전체에 붙이면 기존 열·타입이 같고 북마크 열이 늘며,
        반응이 없는 회원은 0이다(리뷰 4)."""
        import mart

        wed = MONDAY + timedelta(days=2)
        sample(spark, store)
        posts = store.read("clean/posts", [SUNDAY])
        mart.received(store, [wed], posts).drop("dt").createOrReplaceTempView("received")
        store.read("clean/users", [SUNDAY]).createOrReplaceTempView("members")
        columns = [f"received_{kind}_count" for kind in ("like", "bookmark", "comment", "follow")]
        joined = spark.sql(
            f"SELECT user_id, {', '.join(columns)} FROM members LEFT JOIN received USING(user_id)"
        ).fillna(0, subset=columns)
        assert {name: kind for name, kind in joined.dtypes if name in columns} == dict.fromkeys(
            columns, "bigint"
        )
        found = {row.user_id: row for row in joined.collect()}
        assert [found[6][name] for name in columns] == [0, 0, 0, 0]  # 반응 없는 회원
        assert found[1].received_bookmark_count == 1

    def test_the_grw_d2_check_removes_self_rows_before_counting_pairs(self, spark, store):
        """GRW-D2 검증식: 자기 반응을 먼저 빼고 고유 쌍을 센다. 고유 쌍에서 원시 자기 행을
        빼면 자기 좋아요를 여러 번 켠 날 값이 모자란다(리뷰 4)."""
        import mart

        wed = MONDAY + timedelta(days=2)
        w = sample(spark, store)
        w.add("reactions", wed, *(("like", True, 1, 100, at(wed, h)) for h in (4, 5, 6)))
        w.save(days=[wed])
        posts = store.read("clean/posts", [SUNDAY])
        posts.createOrReplaceTempView("posts")
        store.read("clean/reactions", [wed]).createOrReplaceTempView("reactions")
        expected = spark.sql(
            "SELECT count(DISTINCT r.user_id, r.post_id) AS n FROM reactions r "
            "JOIN posts p USING(post_id) "
            "WHERE r.is_added AND r.reaction_type = 'like' AND r.user_id != p.author_id"
        ).first()["n"]
        got = mart.received(store, [wed], posts).groupBy().sum("received_like_count").first()[0]
        assert got == expected == 3  # (3, 100), (4, 200), (3, 300)
        pairs = spark.sql(
            "SELECT count(DISTINCT user_id, post_id) FROM reactions "
            "WHERE is_added AND reaction_type = 'like'"
        ).first()[0]
        self_rows = mart.received_rows(store, [wed], posts).where("kind = 'like' AND is_self")
        assert pairs - self_rows.count() == 0  # 틀린 식: 4쌍 − 자기 행 4 = 0

    def test_against_member_retention_received_the_only_gap_is_self_and_repeats(self, spark, store):
        """지금 member_retention.RECEIVED와 같은 날을 셈. 차이는 자기 반응과 다시 켠 좋아요뿐."""
        import mart
        import member_retention

        wed = MONDAY + timedelta(days=2)
        sample(spark, store)
        posts = store.read("clean/posts", [SUNDAY])
        posts.select("post_id", "author_id").createOrReplaceTempView("authors")
        for name in ("reactions", "comment_changes", "relations"):
            store.read(f"clean/{name}", [wed]).createOrReplaceTempView(name)
        old = {row.user_id: row.asDict() for row in spark.sql(member_retention.RECEIVED).collect()}
        new = {row.user_id: row.asDict() for row in mart.received(store, [wed], posts).collect()}
        # 작성자 1: 옛 계산 좋아요 4(3이 100에 두 번, 자기 1, 광고 글 300), 새 계산 2
        assert (old[1]["received_like_count"], new[1]["received_like_count"]) == (4, 2)
        assert (old[1]["received_comment_count"], new[1]["received_comment_count"]) == (2, 1)
        assert old[2]["received_like_count"] == new[2]["received_like_count"] == 1
        # 광고 글(300)의 좋아요는 이 함수도 셈. 거르는 것은 부르는 쪽(creator_weekly)이다.
        rows = mart.received_rows(store, [wed], posts)
        assert rows.where("kind = 'like' AND is_self").count() == 1
