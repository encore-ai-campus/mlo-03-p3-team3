"""MariaDB의 하루 사본(transforms/db_daily.py)과 추천 기록의 정리(lake_daily.py).

실제로 표를 만드는 시험은 pyspark 3.5.8과 Java 17이 있을 때만 돈다. CI에는 없어 건너뛴다.
"""

import json
import re
from contextlib import nullcontext
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace

import creator_weekly
import daily
import db_daily as job
import lake
import lake_daily
import pytest
from daily import FAKE_IDS, SERVED
from members_daily import members_of
from sqlalchemy import text

from tests.batch import make

ROOT = Path(__file__).resolve().parents[4]

DAY = date(2026, 12, 30)
EXAMPLES = ROOT / "contracts/events/examples"
DB_TABLES = "posts post_hashtags hashtags media_assets post_likes bookmarks follows".split()


def put(db, table: str, **values) -> None:
    names = ", ".join(values)
    db.execute(
        text(f"INSERT INTO tmi.{table} ({names}) VALUES (:{', :'.join(values)})"),
        values,
    )


@pytest.fixture
def db(split_db):
    """설치 SQL과 열이 같은 DB. 없는 열을 읽으면 여기서 실패한다."""
    engine = split_db("tmi", "tmi_admin", CHAR_LENGTH=len)
    with engine.begin() as connection:
        for name in DB_TABLES:
            make(connection, f"tmi.{name}")
        for name in ("dq_checks", "dq_check_runs"):
            make(connection, f"tmi_admin.{name}")
    return engine


def fill(db) -> None:
    at = "2026-12-30 01:02:03.004000"
    with db.begin() as connection:
        for number, status in ((1, "active"), (2, "deleted"), (3, "ad")):
            put(
                connection,
                "posts",
                id=number,
                author_id=7,
                title="제목",
                content="한글 본문🎉",
                status=status,
                version=2,
                like_count=1,
                comment_count=0,
                created_at=at,
                updated_at=at,
                deleted_at=at if status == "deleted" else None,
            )
        put(connection, "hashtags", id=5, name="여행")
        put(connection, "post_hashtags", post_id=1, hashtag_id=5, position=0)
        photo = {"kind": "image", "status": "ready", "sort_order": 0, "duration_ms": None}
        put(connection, "media_assets", id=11, post_id=1, storage_key="a.webp", **photo)
        put(connection, "media_assets", id=12, post_id=None, storage_key="ad.webp", **photo)
        put(connection, "post_likes", user_id=8, post_id=1, created_at=at)
        put(connection, "bookmarks", user_id=8, post_id=1, created_at=at)
        put(connection, "follows", follower_id=8, followee_id=7, created_at=at)


def test_only_the_length_of_the_text_is_read():
    schema, query = job.COPIES["db_posts"]
    names = {column.split()[0] for column in schema.split(", ")}
    assert not names & {"title", "content"}
    assert set(re.findall(r"(?<!CHAR_LENGTH\()\b(title|content)\b", query)) == set()


def test_every_copy_becomes_one_clean_table():
    assert {source for source, _ in job.TABLES.values()} == job.COPIES.keys()


def test_the_checked_keys_are_the_ones_in_the_table_list():
    listed = json.loads((ROOT / "contracts/lake/tables.json").read_text(encoding="utf-8"))
    for name in job.COPIES:
        assert ["dt", *job.KEYS[name].split(", ")] == listed[f"raw.{name}"]["key"]


def test_every_event_the_server_shows_exists():
    assert set(SERVED) <= {kind for kind, _ in lake.KNOWN}


# ---- Spark ----


def rows(store, table: str, day: date = DAY) -> list[dict]:
    return [row.asDict() for row in store.read(table, [day]).collect()]


def results(db) -> dict[str, tuple[str, float]]:
    query = "SELECT check_id, status, observed FROM tmi_admin.dq_check_runs"
    with db.connect() as connection:
        return {row.check_id: (row.status, row.observed) for row in connection.execute(text(query))}


def test_a_copy_with_the_same_key_twice_is_not_used(spark, store, db):
    fill(db)
    with db.begin() as connection:
        put(connection, "post_hashtags", post_id=1, hashtag_id=5, position=1)

    with pytest.raises(SystemExit):
        job.run_day(spark, store, db, DAY)
    assert results(db) == {"DQ-U10": ("fail", 1)}
    assert not any(store.has(table, DAY) for table in job.TABLES)


def test_rows_lost_on_the_way_to_clean_fail_the_job(spark, store, db, monkeypatch):
    fill(db)
    write = lake.Lake.write

    def loses(self, frame, table, day, *by):
        write(self, frame.limit(2) if table == "clean/posts" else frame, table, day, *by)

    monkeypatch.setattr(lake.Lake, "write", loses)
    with pytest.raises(SystemExit):
        job.run_day(spark, store, db, DAY)
    assert results(db) == {"DQ-U10": ("pass", 0), "DQ-C10": ("fail", 1)}


def test_the_copy_has_everything_and_only_lengths_of_text(spark, store, db):
    fill(db)
    made = job.run_day(spark, store, db, DAY)

    assert made == {
        "clean/posts": 3,
        "clean/post_hashtags": 1,
        "clean/post_media": 2,
        "clean/post_likes": 1,
        "clean/bookmarks": 1,
        "clean/follows": 1,
    }
    posts = {row["post_id"]: row for row in rows(store, "clean/posts")}
    assert {n: row["post_status"] for n, row in posts.items()} == {
        1: "active",
        2: "deleted",
        3: "ad",
    }
    assert posts[1]["title_length"] == 2 and posts[1]["content_length"] == 6
    assert posts[1]["post_deleted_at"] is None and posts[2]["post_deleted_at"]
    spark.sql("SET TIME ZONE 'UTC'")
    saved = store.read("clean/posts", [DAY]).selectExpr("string(post_created_at) AS at")
    assert {row.at for row in saved.collect()} == {"2026-12-30 01:02:03.004"}
    [tag] = rows(store, "clean/post_hashtags")
    assert (tag["tag_name"], tag["tag_position"]) == ("여행", 0)
    [follow] = rows(store, "clean/follows")
    assert (follow["user_id"], follow["target_user_id"]) == (8, 7)
    # 작성자 주간 집계가 이 사본의 열 이름으로 팔로워를 센다
    counted = creator_weekly.followers(store, DAY).collect()
    assert [(row["author_id"], row["count"]) for row in counted] == [(7, 1)]
    assert results(db) == {"DQ-U10": ("pass", 0), "DQ-C10": ("pass", 0)}
    assert {row["post_id"] for row in rows(store, "clean/post_media")} == {1, None}
    # 여섯 표가 같은 시각의 사본이다.
    assert len({row["captured_at"] for table in job.TABLES for row in rows(store, table)}) == 1


def test_a_finished_copy_never_changes(spark, store, db):
    fill(db)
    job.run_day(spark, store, db, DAY)
    with db.begin() as connection:
        connection.execute(text("UPDATE tmi.posts SET status = 'hidden'"))
        connection.execute(text("DELETE FROM tmi.post_likes"))

    job.run_day(spark, store, db, DAY)
    assert {row["post_status"] for row in rows(store, "clean/posts")} == {"active", "deleted", "ad"}
    # 다음 날의 사본에는 바뀐 값과, 한 건도 없는 표도 있다.
    made = job.run_day(spark, store, db, DAY + timedelta(days=1))
    assert made["clean/post_likes"] == 0
    later = rows(store, "clean/posts", DAY + timedelta(days=1))
    assert {row["post_status"] for row in later} == {"hidden"}


def test_a_day_with_old_column_names_is_made_again_from_its_copy(spark, store, db):
    """#518 전에 만든 날과 이름이 다르면 Hive에 함께 등록할 수 없다."""
    fill(db)
    job.run_day(spark, store, db, DAY)
    old = store.read("raw/db_follows", [DAY]).drop("dt")
    store.write(old, "clean/follows", DAY)
    with db.begin() as connection:
        connection.execute(text("DELETE FROM tmi.follows"))

    assert job.run_day(spark, store, db, DAY)["clean/follows"] == 1
    [follow] = rows(store, "clean/follows")
    assert (follow["user_id"], follow["target_user_id"]) == (8, 7)


@pytest.mark.parametrize("copied", [True, False])
def test_a_past_day_is_never_copied_from_todays_database(monkeypatch, copied):
    ran = []
    monkeypatch.setenv("ANALYTICS_DATABASE_URL", "sqlite://")
    monkeypatch.setenv("LAKE_DIR", "hdfs:///")
    monkeypatch.setattr("sys.argv", ["db_daily", "--date", "2026-12-29"])
    monkeypatch.setattr(job, "yesterday", lambda: DAY)
    monkeypatch.setattr(daily, "recorded", lambda *args: nullcontext({}))
    monkeypatch.setattr(daily, "session", lambda name: SimpleNamespace(stop=lambda: None))
    monkeypatch.setattr(job, "Lake", lambda *args: SimpleNamespace(has=lambda *args: copied))
    monkeypatch.setattr(job, "run_day", lambda *args: ran.append(args[-1]) or {})
    if copied:
        job.main()
    else:
        with pytest.raises(SystemExit, match="사본이 없습니다"):
            job.main()
    assert ran == ([date(2026, 12, 29)] if copied else [])


def test_the_registry_keys_are_columns_the_job_writes():
    registry = json.loads((ROOT / "contracts/lake/tables.json").read_text(encoding="utf-8"))
    for table, (_, columns) in job.TABLES.items():
        made = {column.split(" AS ")[-1] for column in columns.split(", ")}
        assert set(registry[table.replace("/", ".")]["key"]) - {"dt"} <= made, table


def test_a_copy_that_stopped_halfway_is_taken_again(spark, store, db, monkeypatch):
    """멈춘 사본의 일부를 남겨 두면 글과 태그가 다른 시점의 것이 된다."""
    fill(db)
    write = lake.Lake.write

    def stops(self, frame, table, day, *by):
        if table == "raw/db_post_likes":
            raise OSError("HDFS")
        write(self, frame, table, day, *by)

    monkeypatch.setattr(lake.Lake, "write", stops)
    with pytest.raises(OSError):
        job.run_day(spark, store, db, DAY)
    assert not store.has("clean/posts", DAY)
    monkeypatch.setattr(lake.Lake, "write", write)
    with db.begin() as connection:
        connection.execute(text("DELETE FROM tmi.posts WHERE id = 3"))

    assert job.run_day(spark, store, db, DAY)["clean/posts"] == 2


def test_an_empty_database_leaves_no_copy(spark, store, db):
    with pytest.raises(SystemExit):
        job.run_day(spark, store, db, DAY)
    assert not store.has("raw/db_posts", DAY)


def example(name: str, **changes) -> dict:
    body = json.loads((EXAMPLES / f"{name}.json").read_text(encoding="utf-8"))
    payload = body["payload"] | changes.pop("payload", {})
    # 예시마다 날짜가 달라 같은 날로 맞춘다.
    return body | {"occurred_at": f"{DAY}T03:00:00.000Z"} | changes | {"payload": payload}


def test_a_served_page_becomes_one_row_for_each_post(spark, store):
    """계약의 예시가 clean까지 간다. 노출에는 같은 추천 번호가 남는다."""
    from pyspark.sql import functions as F

    served = example("feed.served.v1", payload={"first_position": 21})
    shown = example("post.exposed.v1")
    before = example("post.exposed.v1", event_id="0c1d2e3f-0000-4000-8000-000000000002")
    del before["payload"]["feed_request_id"]
    empty = example("feed.served.v1", event_id="0c1d2e3f-0000-4000-8000-000000000003")
    empty["payload"]["post_ids"] = None
    raw = spark.createDataFrame(
        [
            ("t", 0, n, json.dumps(body, ensure_ascii=False))
            for n, body in enumerate((served, shown, before, empty, served))
        ],
        "topic STRING, partition INT, offset BIGINT, value_text STRING",
    )
    judged = lake_daily.judged(raw.withColumn("dt", F.lit(DAY)), DAY)
    lake_daily.refine(store, judged, [DAY], [DAY])

    pages = sorted(rows(store, "clean/feed_served"), key=lambda row: row["served_position"])
    body = served["payload"]
    assert [
        (row["post_id"], row["served_position"], row["candidate_source"]) for row in pages
    ] == list(zip(body["post_ids"], (21, 22, 23), body["candidate_sources"], strict=True))
    assert {row["feed_request_id"] for row in pages} == {body["feed_request_id"]}
    assert {
        row["event_id"]: row["feed_request_id"] for row in rows(store, "clean/post_exposures")
    } == {
        shown["event_id"]: body["feed_request_id"],
        before["event_id"]: None,
    }
    out = {(row["offset"], row["rule_id"]) for row in rows(store, "clean/excluded_rows")}
    assert out == {(3, "DQ-C01"), (4, "DQ-U01")}


def test_receiving_a_feed_is_not_an_activity(spark):
    served, shown = example("feed.served.v1"), example("post.exposed.v1", payload={"user_id": 77})
    assert served["payload"]["user_id"] < FAKE_IDS
    events = [(body["event_type"], body["payload"]["user_id"]) for body in (served, shown)]
    frame = spark.createDataFrame(events, "event_type STRING, user_id BIGINT")
    assert [row.user_id for row in members_of(frame).collect()] == [77]


def test_search_pages_keep_ranks_without_multiplying_searches(spark, store):
    """서버 재요청·전송 재시도·정렬 전환을 구분하고 게시글 클릭과 연결한다."""
    from pyspark.sql import functions as F

    def page(n, **changes):
        return example(
            "search.served.v1",
            event_id=f"1306dc83-aedb-40cb-8c11-{n:012d}",
            payload=changes,
        )

    first = page(1, first_position=1, post_ids=[50607, 50606])
    second = page(2)
    events = [
        example("search.completed.v1"),
        page(3, first_position=1, sort="latest", post_ids=[50607]),
        example("search.refined.v1"),
        first,
        second,
        second,  # 같은 event_id를 재전송
        page(4),  # 응답 내용이 같은 재요청
        page(5, post_ids=[]),
        example("search.result_clicked.v1"),
    ]
    raw = spark.createDataFrame(
        [("t", 0, i, json.dumps(body)) for i, body in enumerate(events)],
        "topic STRING, partition INT, offset BIGINT, value_text STRING",
    )
    judged = lake_daily.judged(raw.withColumn("dt", F.lit(DAY)), DAY).cache()
    try:
        lake_daily.refine(store, judged, [DAY], [DAY])
    finally:
        judged.unpersist()

    [search] = rows(store, "clean/searches")
    [change] = rows(store, "clean/search_refinements")
    [click] = rows(store, "clean/search_clicks")
    assert search["search_id"] == change["search_id"] == click["search_id"]
    [excluded] = rows(store, "clean/excluded_rows")
    assert excluded["offset"] == 5 and excluded["rule_id"] == "DQ-U01"
    recorded = rows(store, "clean/events")
    assert sum(e["event_type"] == "search.served" for e in recorded) == 5
    results = rows(store, "clean/search_results")
    assert len(results) == 5
    assert {r["search_id"] for r in results} == {search["search_id"]}
    assert all(r["rank_basis"] == "search" and r["search_scope"] == "posts" for r in results)
    assert not {"user_id", "keyword_id", "query", "session_id", "token"} & set(results[0])
    popular = sorted((r for r in results if r["sort"] == click["sort"]), key=lambda r: r["rank"])
    assert [(r["post_id"], r["rank"]) for r in popular] == [
        (50607, 1),
        (50606, 2),
        (50605, 3),
        (50602, 4),
    ]
    assert click["object_type"] == "post"
    assert popular[click["rank"] - 1]["post_id"] == click["object_id"]
    assert popular[click["rank"] - 1]["event_id"] == second["event_id"]
    assert "search.served" in SERVED
