"""노출 한 번이 한 행인 표와 회원별 관심(transforms/feed_daily.py).

이벤트 계약의 예시를 lake_daily로 정리한 뒤 만든다. pyspark 3.5.8과 Java 17이 없으면 건너뛴다.
"""

import itertools
import json
import re
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import feed_daily as job
import lake
import lake_daily
import pytest
import silver

ROOT = Path(__file__).resolve().parents[4]

DAY = date(2026, 12, 28)
NEXT = DAY + timedelta(days=1)
ME, AUTHOR = 16301, 7
EXAMPLES = ROOT / "contracts/events/examples"
NOON = datetime(2026, 12, 28, 3, tzinfo=UTC)
number = itertools.count(1)


def message(name: str, at: datetime, event_seq=None, session_id=None, **payload) -> dict:
    [path] = EXAMPLES.glob(f"{name}.v*.json")
    body = json.loads(path.read_text(encoding="utf-8"))
    body |= {"event_id": f"e{next(number)}", "occurred_at": at.isoformat()}
    if "event_seq" in body:
        body["event_seq"] = event_seq or next(number)
    if session_id:
        body["session_id"] = session_id
    kept = {k: v for k, v in body["payload"].items() if k not in OPTIONAL}
    return body | {"payload": kept | ({"user_id": ME} if "user_id" in kept else {}) | payload}


OPTIONAL = {"impression_id", "from_impression_id", "feed_request_id", "started_at"}


def seconds(n: float) -> timedelta:
    return timedelta(seconds=n)


def shown(impression: str, start: datetime = NOON, ms: int = 6000, **payload) -> dict:
    """start부터 ms 동안 보인 글. 이벤트의 시각은 사라진 때다."""
    session_id = payload.pop("session_id", None)
    values = {"post_id": 1, "surface": "home_recommended", "visible_ms": ms} | payload
    end = start + timedelta(milliseconds=ms)
    return message("post.exposed", end, None, session_id, impression_id=impression, **values)


def viewed(impression: str, at: datetime, **payload) -> dict:
    return message("post.viewed", at, impression_id=impression, **{"post_id": 1} | payload)


def like(at: datetime, added: bool = True, **payload) -> dict:
    return message(f"like.{'added' if added else 'removed'}", at, **{"post_id": 1} | payload)


def repost(at: datetime, added: bool = True, **payload) -> dict:
    return message(f"repost.{'added' if added else 'removed'}", at, **{"post_id": 1} | payload)


class Feed:
    def __init__(self, spark, root, monkeypatch):
        self.spark, self.store = spark, lake.Lake(spark, root)
        self.checks: dict = {}
        self.force: dict = {}
        monkeypatch.setattr(job, "save_checks", self.save)
        monkeypatch.setattr(job, "require", lambda *_: None)  # 조건은 test_silver.py가 본다.
        monkeypatch.setattr(job, "yesterday", lambda: NEXT)

    def save(self, _engine, day, observed):
        observed = observed | {k: v for k, v in self.force.items() if k in observed}
        self.checks[day] = self.checks.get(day, {}) | observed
        return [
            name
            for name, value in observed.items()
            if not lake_daily.passed(name, value) and lake_daily.CHECKS[name].severity == "critical"
        ]

    def events(self, *bodies, days=(DAY, NEXT)):
        from pyspark.sql import functions as F

        rows = [("t", 0, n, json.dumps(body)) for n, body in enumerate(bodies)]
        schema = "topic STRING, partition INT, offset BIGINT, value_text STRING"
        raw = self.spark.createDataFrame(rows, schema).withColumn("dt", F.lit(days[-1]))
        judged = lake_daily.judged(raw, days[-1])
        assert judged.where("rule_id IS NOT NULL").count() == 0
        lake_daily.refine(self.store, judged, list(days), [])

    def copies(self, posts=((1, AUTHOR, "active"), (2, AUTHOR, "active")), tags=(), media=()):
        def save(rows, schema, table):
            self.store.write(self.spark.createDataFrame(list(rows), schema), table, NEXT)

        at = NOON - timedelta(days=9)
        save(
            [(*post, 20, at) for post in posts],
            "post_id BIGINT, author_id BIGINT, post_status STRING, content_length INT, "
            "post_created_at TIMESTAMP",
            job.POSTS,
        )
        save(tags, "post_id BIGINT, hashtag_id BIGINT, tag_name STRING", job.HASHTAGS)
        save(media, "post_id BIGINT, media_kind STRING, media_status STRING", job.MEDIA)

    def run(self, day: date = NEXT):
        return list(job.run_day(self.spark, self.store, None, day))

    def fact(self, day: date = DAY) -> dict[str, dict]:
        rows = self.store.read(job.FACT, [day]).collect()
        assert len({row.impression_id for row in rows}) == len(rows)
        return {row.impression_id: row.asDict() for row in rows}


@pytest.fixture
def feed(spark, tmp_path, monkeypatch):
    made = Feed(spark, (tmp_path / "lake").as_uri(), monkeypatch)
    made.copies()
    return made


def test_reactions_before_thirty_minutes_are_joined(feed):
    edge = NOON + timedelta(minutes=30)
    feed.events(
        shown("a"),
        like(NOON + seconds(2)),  # 보는 도중
        shown("b", post_id=2),
        like(edge, post_id=2),  # 정확히 30분 뒤
        message("bookmark.added", edge - seconds(1), post_id=2),
    )
    feed.run()
    fact = feed.fact()

    assert fact["a"]["is_liked"] and not fact["a"]["is_bookmarked"]
    assert not fact["b"]["is_liked"] and fact["b"]["is_bookmarked"]
    assert feed.checks[DAY]["DQ-C06"] == feed.checks[DAY]["DQ-S10"] == 0


def test_a_reaction_belongs_to_the_latest_exposure_only(feed):
    feed.events(
        shown("a"),
        shown("b", NOON + seconds(60)),
        like(NOON + seconds(90)),
        message("follow.created", NOON + seconds(95), follower_id=ME, followee_id=AUTHOR),
    )
    feed.run()
    fact = feed.fact()

    assert [fact[name]["is_liked"] for name in "ab"] == [False, True]
    assert [fact[name]["is_author_followed"] for name in "ab"] == [False, True]


def test_the_number_from_the_screen_wins_over_time(feed):
    """먼저 본 노출에서 누른 것을 화면이 알려 주면 나중 노출에 붙이지 않는다."""
    feed.events(
        shown("a"),
        shown("b", NOON + seconds(60)),
        like(NOON + seconds(90), impression_id="a"),
        # 프로필처럼 피드가 아닌 곳에서 누른 반응은 어디에도 붙이지 않는다.
        message("bookmark.added", NOON + seconds(91), post_id=1, impression_id="elsewhere"),
    )
    feed.run()
    fact = feed.fact()

    assert [fact[name]["is_liked"] for name in "ab"] == [True, False]
    assert not fact["a"]["is_bookmarked"] and not fact["b"]["is_bookmarked"]


def test_a_like_in_the_detail_page_goes_back_to_the_feed(feed):
    later = NOON + seconds(60)
    feed.events(
        shown("a"),
        viewed("detail", NOON + seconds(10), from_impression_id="a"),
        shown("detail", NOON + seconds(10), surface="post_detail"),
        like(NOON + seconds(20), impression_id="detail"),
        shown("b", later),
    )
    feed.run()
    fact = feed.fact()

    assert fact["a"]["is_liked"] and fact["a"]["is_detail_opened"]
    assert not fact["b"]["is_liked"] and not fact["b"]["is_detail_opened"]
    # 상세 노출은 남기되 반응은 비워 두 번 세지 않는다.
    assert fact["detail"]["is_liked"] is None and fact["detail"]["is_detail_opened"] is None


def test_only_the_last_state_within_thirty_minutes_counts(feed):
    late = NOON + timedelta(minutes=31)
    feed.events(
        shown("a"),
        like(NOON + seconds(5), event_seq=1001),
        like(NOON + seconds(6), added=False, event_seq=1002),
        shown("b", post_id=2),
        like(NOON + seconds(7), post_id=2, event_seq=1003),
        like(late, added=False, post_id=2, event_seq=1004),
        message("comment.created", NOON + seconds(8), post_id=1, author_id=ME, comment_id=5),
        message("comment.deleted", NOON + seconds(9), post_id=1, author_id=ME, comment_id=5),
    )
    feed.run()
    fact = feed.fact()

    assert not fact["a"]["is_liked"] and not fact["a"]["is_commented"]
    assert fact["b"]["is_liked"]


def test_a_reaction_after_midnight_joins_the_day_before(feed):
    midnight = datetime(2026, 12, 28, 15, tzinfo=UTC)  # 한국 시간 12월 29일 0시
    feed.events(
        shown("a", midnight - timedelta(minutes=5)),
        like(midnight + timedelta(minutes=5)),
        shown("b", midnight - seconds(3)),  # 사라진 날에 들어간다.
    )
    feed.run()

    assert feed.fact(DAY)["a"]["is_liked"] is False  # 0시 직전에 다시 본 노출에 붙는다.
    assert feed.fact(NEXT)["b"]["is_liked"] is True


def test_not_interested_is_empty_until_the_button_exists(feed):
    recorded = (NOON - seconds(20)).isoformat()
    feed.events(
        shown("old"),
        shown("new", post_id=2, started_at=recorded),
        shown("latest", post_id=2, started_at=recorded, surface="home_latest"),
        shown("no", started_at=recorded),
        message("post.not_interested", NOON + seconds(3), post_id=1, impression_id="no"),
    )
    feed.run()
    fact = feed.fact()

    assert {name: row["is_not_interested"] for name, row in fact.items()} == {
        "old": None,
        "new": False,
        "latest": None,
        "no": True,
    }
    text = feed.store.read(job.FACT, [DAY]).selectExpr("impression_id", "string(exposed_at) AS at")
    at = {row.impression_id: row["at"] for row in text.collect()}
    assert at["old"] == "2026-12-28 03:00:00" and at["new"] == "2026-12-28 02:59:40"


def test_undone_not_interested_is_false(feed):
    start = NOON.isoformat()
    feed.events(
        shown("a", started_at=start),
        message("post.not_interested", NOON + seconds(3), post_id=1, impression_id="a"),
        message("post.interest_restored", NOON + seconds(5), post_id=1),
    )
    feed.run()
    assert feed.fact()["a"]["is_not_interested"] is False


def test_the_reason_for_the_recommendation_is_joined(feed):
    page = {"feed_request_id": "r", "post_ids": [2, 1], "first_position": 1}
    feed.events(
        message(
            "feed.served",
            NOON - timedelta(days=1),
            **page,
            candidate_sources=["popular", "discovery"],
        ),
        *[
            message(
                "feed.served",
                NOON - seconds(n),
                **page,
                candidate_sources=["popular", "discovery"],
            )
            for n in (3, 2)  # 같은 쪽을 두 번 받아도 노출은 한 행이다.
        ],
        shown("a", feed_request_id="r"),
        shown("b", post_id=2),
        days=(DAY - timedelta(days=1), DAY, NEXT),
    )
    feed.run()
    fact = feed.fact()

    assert fact["a"]["candidate_source"] == "discovery" and fact["b"]["candidate_source"] is None
    assert feed.checks[DAY]["DQ-S12"] == 0.5
    assert "DQ-S12" not in feed.checks.get(DAY - timedelta(days=1), {})


def test_who_and_which_posts_are_kept(feed, spark):
    feed.copies(posts=((1, AUTHOR, "active"), (3, AUTHOR, "ad")))
    spark_members = spark.createDataFrame([(900,)], "user_id BIGINT")
    feed.store.write(spark_members, job.VIRTUAL, NEXT)
    simulated = "feed0257-0000-4000-8000-000000000001"
    feed.events(
        shown("member"),
        shown("guest", user_id=None),
        shown("listed", user_id=900),
        shown("simulated", session_id=simulated),
        shown("made-up", user_id=9_000_000_001, session_id=simulated),
        shown("ad", post_id=3),
        shown("nowhere", post_id=4),
        shown("fresh", post_id=5),
        message("post.created", NOON - seconds(60), post_id=5, author_id=8),
    )
    feed.run()
    fact = feed.fact()

    assert {name: row["is_virtual"] for name, row in fact.items()} == {
        "member": False,
        "guest": False,
        "listed": True,
        "simulated": True,
        "fresh": False,
    }
    assert fact["guest"]["is_liked"] is None and fact["fresh"]["author_id"] == 8
    checks = feed.checks[DAY]
    assert checks["DQ-C06"] == 0 and checks["DQ-R06"] == 1 and checks["DQ-C07"] == 1 / 5


def test_two_videos_are_still_one_row(feed):
    movie = {"impression_id": "a", "post_id": 1, "surface": "home_recommended"}
    feed.events(
        shown("a"),
        message("video.watched", NOON + seconds(5), **movie, duration_ms=1000, covered_ms=1000),
        message("video.watched", NOON + seconds(6), **movie, duration_ms=3000, covered_ms=1000),
        shown("b", post_id=2, ms=300),
    )
    feed.run()
    fact = feed.fact()

    assert float(fact["a"]["video_covered_ratio"]) == 0.5
    assert fact["b"]["video_covered_ratio"] is None
    assert (fact["a"]["is_interested"], fact["a"]["is_skipped"]) == (True, False)
    assert (fact["b"]["is_interested"], fact["b"]["is_skipped"]) == (False, True)


def test_interest_counts_every_tag_and_the_author(feed):
    feed.copies(tags=((1, 10, "여행"), (1, 11, "바다"), (1, 12, job.SOURCE_TAG), (2, 10, "여행")))
    feed.events(
        shown("a"),
        shown("b", post_id=2, ms=300),
        shown("c", NOON + timedelta(days=1), post_id=2, ms=1000),
        like(NOON + timedelta(days=1, seconds=1), post_id=2),
        shown("guest", user_id=None),
        shown("detail", surface="post_detail"),
    )
    feed.run()

    def interest(day):
        rows = feed.store.read(job.INTEREST, [day]).collect()
        return {
            (r.interest_type, r.interest_id): (r.impression_count, r.interested_count)
            for r in rows
            if r.user_id == ME
        }

    assert interest(DAY) == {("tag", 10): (2, 1), ("tag", 11): (1, 1), ("author", AUTHOR): (2, 1)}
    assert interest(NEXT)["author", AUTHOR] == (3, 2) == interest(NEXT)["tag", 10]
    assert feed.checks[NEXT]["DQ-S11"] == 0


def test_stronger_reactions_give_more_points(feed):
    feed.events(
        shown("a"),  # 5초 이상 봤다: 0.25
        shown("b", NOON + timedelta(hours=1)),
        like(NOON + timedelta(hours=1, seconds=1)),  # 보고 좋아요: 0.75
        shown("c", NOON + timedelta(hours=2)),
        message("bookmark.added", NOON + timedelta(hours=2, seconds=1), post_id=1),  # 1점까지
        shown("d", NOON + timedelta(hours=3), ms=300),  # 지나쳤다: 0
    )
    feed.run()
    rows = feed.store.read(job.INTEREST, [DAY]).where("interest_type = 'author'").collect()
    assert [float(r.interest_points) for r in rows] == [2.0]


def test_a_repost_gives_one_point_like_a_bookmark(feed):
    hours = [NOON + timedelta(hours=n) for n in range(4)]
    feed.events(
        shown("only", hours[0], ms=900),
        repost(hours[0] + seconds(1)),  # 리포스트만: 1점
        shown("all", hours[1]),
        like(hours[1] + seconds(1)),
        repost(hours[1] + seconds(2)),
        message("bookmark.added", hours[1] + seconds(3), post_id=1),  # 모두 더해도 1점
        shown("undone", hours[2], ms=900),
        repost(hours[2] + seconds(1), event_seq=9001),
        repost(hours[2] + seconds(2), added=False, event_seq=9002),  # 취소했으면 0점
        shown("none", hours[3], ms=900),
        shown("guest", hours[3], user_id=None),
    )
    feed.run()
    fact = feed.fact()

    assert {name: row["is_reposted"] for name, row in fact.items()} == {
        "only": True,
        "all": True,
        "undone": False,
        "none": False,
        "guest": None,
    }
    feed.spark.createDataFrame(
        feed.store.read(job.FACT, [DAY]).collect(), feed.store.read(job.FACT, [DAY]).schema
    ).createOrReplaceTempView("recent")
    rows = feed.spark.sql(job.MINE_SQL).collect()
    assert {r.impression_id: (float(r.points), r.liked_it) for r in rows} == {
        "only": (1.0, True),
        "all": (1.0, True),
        "undone": (0.0, False),
        "none": (0.0, False),
    }


def test_days_saved_before_reposts_are_still_counted(feed):
    """리포스트 열이 없는 날도 28일 관심에 전과 같이 들어간다."""
    feed.events(shown("a"), like(NOON + seconds(1)), shown("b", NOON + timedelta(days=1)))
    feed.run()
    old = feed.store.read(job.FACT, [DAY]).drop("is_reposted", "dt").localCheckpoint()
    feed.store.write(old, job.FACT, DAY)

    def points():
        rows = feed.store.read(job.INTEREST, [NEXT]).where("interest_type = 'author'").collect()
        return [(r.impression_count, float(r.interest_points)) for r in rows]

    before = points()
    job.build_interest(feed.spark, feed.store, None, NEXT)
    assert points() == before == [(2, 1.0)]
    job.build_interest(feed.spark, feed.store, None, DAY)  # 그 열이 있는 날이 하나도 없다.


def test_dimensions_hold_the_current_values(feed):
    feed.copies(media=((1, "image", "attached"), (1, "video", "attached"), (2, "image", "deleted")))
    feed.events(shown("a"))
    feed.run()
    feed.run()  # 다시 만들어도 늘지 않는다.

    read = feed.spark.read.parquet
    posts = {row.post_id: row for row in read(feed.store.path(job.DIM_POST)).collect()}
    assert {n: row.content_type for n, row in posts.items()} == {1: "video", 2: "text"}
    dates = read(feed.store.path(job.DIM_DATE)).where("dt = DATE'2026-12-27'").collect()
    assert [tuple(row) for row in dates] == [
        (date(2026, 12, 27), date(2026, 12, 21), date(2026, 12, 1), 6, True)
    ]


def test_members_come_from_the_copy_that_already_exists(feed):
    feed.events(shown("a"))
    feed.run()  # 회원 사본이 없어도 노출 표는 만든다.
    path = Path(feed.store.path(job.DIM_USER).removeprefix("file:"))
    assert not path.exists() and feed.fact().keys() == {"a"}

    copied = feed.spark.createDataFrame(
        [(ME, "active", DAY, False), (900, "withdrawn", DAY, True)],
        "user_id BIGINT, status STRING, joined_date DATE, is_virtual BOOLEAN",
    )
    feed.store.write(copied, job.MEMBERS, DAY)
    feed.run()
    rows = feed.spark.read.parquet(str(path)).collect()
    assert {row.user_id: (row.user_status, row.is_virtual) for row in rows} == {
        ME: ("active", False),
        900: ("withdrawn", True),
    }
    text = (ROOT / "docs/data/gold-dictionary.md").read_text(encoding="utf-8")
    part = text.split("### `mart.dim_user`\n")[1].split("\n#")[0]
    assert set(rows[0].asDict()) == set(re.findall(r"^\| `(\w+)`", part, re.M))


@pytest.mark.slow
def test_a_failed_day_keeps_what_was_saved(feed):
    feed.events(shown("a"))
    feed.run()
    feed.events(shown("a"), shown("b"))
    feed.force = {"DQ-U06": 1}
    with pytest.raises(SystemExit):
        feed.run()
    assert feed.fact().keys() == {"a"}


@pytest.mark.slow
def test_an_old_day_is_built_again_when_its_records_change(feed):
    old = DAY - timedelta(days=3)
    span = [old + timedelta(days=n) for n in range(5)]
    at = NOON - timedelta(days=3)
    feed.events(shown("a", at), days=span)
    feed.run()
    assert feed.fact(old).keys() == {"a"}
    assert job.targets(feed.store, NEXT) == [DAY, NEXT] and job.settled(feed.store, old)

    feed.events(shown("a", at), shown("late", at), days=[old])
    assert job.targets(feed.store, NEXT) == [old, DAY, NEXT]
    feed.run()
    assert feed.fact(old).keys() == {"a", "late"}


def test_nothing_starts_before_the_daily_copy(feed, monkeypatch):
    feed.events(shown("a"))
    monkeypatch.setattr(job, "yesterday", lambda: NEXT + timedelta(days=1))
    monkeypatch.setattr(job, "require", silver.require)
    with pytest.raises(SystemExit, match="lake_daily"):
        feed.run(NEXT + timedelta(days=1))


def test_columns_match_the_data_dictionary(feed):
    text = (ROOT / "docs/data/gold-dictionary.md").read_text(encoding="utf-8")

    def written(table):
        part = text.split(f"### `mart.{table}`\n")[1].split("\n#")[0]
        cells = [line.split("|")[1] for line in part.splitlines() if line.startswith("| `")]
        return {name for cell in cells for name in re.findall(r"`(\w+)`", cell)}

    feed.events(shown("a"))
    feed.run()
    fact = set(feed.store.read(job.FACT, [DAY]).columns)
    assert fact == written("fact_feed_impression") | {"user_id", "is_virtual", "dt"}
    for table in ("dim_date", "dim_post"):
        saved = feed.spark.read.parquet(feed.store.path(f"mart/{table}"))
        assert set(saved.columns) == written(table)
