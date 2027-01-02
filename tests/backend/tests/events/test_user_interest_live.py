"""회원의 지금 관심도(#429, transforms/user_interest_live.py).

같은 행동을 배치(feed_daily)와 스트리밍에 넣어 센 값이 같은지 본다. Spark가 없으면 건너뛴다.
"""

import json
import re
import sqlite3
from datetime import timedelta
from decimal import Decimal
from pathlib import Path

import feed_daily
import pytest
import user_interest_live as job
from sqlalchemy import text

from tests.batch import make
from tests.events import test_feed_daily as batch

ROOT = Path(__file__).resolve().parents[4]


AUTHOR, DAY, ME, NEXT, NOON = batch.AUTHOR, batch.DAY, batch.ME, batch.NEXT, batch.NOON
like, message, seconds, shown = batch.like, batch.message, batch.seconds, batch.shown
repost = batch.repost
feed = batch.feed  # 배치 시험의 준비를 그대로 쓴다.
TODAY = NOON + timedelta(days=1)
TAGS = ((1, 10, "여행"), (1, 12, feed_daily.SOURCE_TAG), (2, 10, "여행"), (2, 11, "바다"))
SQL = (ROOT / "database/migrations/033_add_user_interest_scores.sql").read_text("utf-8")


@pytest.fixture
def db(split_db):
    sqlite3.register_adapter(Decimal, str)  # SQLite에는 DECIMAL이 없다.
    engine = split_db("tmi", "tmi_admin")
    with engine.begin() as made:
        make(made, "tmi.users", "id, status")
        make(made, "tmi.posts", "id, author_id, status")
        make(made, "tmi.hashtags", "id, name")
        make(made, "tmi.post_hashtags", "post_id, hashtag_id")
        key = "user_id, interest_type, interest_id"
        make(made, "tmi_admin.user_interest_scores", ", ".join(job.COLUMNS), key)
        for post in ((1, AUTHOR, "active"), (2, 8, "active"), (3, AUTHOR, "ad")):
            made.execute(text(f"INSERT INTO tmi.posts VALUES {post}"))
        for number, name in {tag: name for _, tag, name in TAGS}.items():
            made.execute(text(f"INSERT INTO tmi.hashtags VALUES {number, name}"))
        for post, number, _ in TAGS:
            made.execute(text(f"INSERT INTO tmi.post_hashtags VALUES {post, number}"))
    return engine


def saved(engine) -> dict:
    with engine.connect() as read:
        rows = read.execute(text("SELECT * FROM tmi_admin.user_interest_scores")).mappings()
        return {(r["user_id"], r["interest_type"], r["interest_id"]): dict(r) for r in rows}


def rows_of(spark, *bodies) -> list[dict]:
    """Kafka에서 받은 것처럼 바이트로 넣는다."""
    values = [(json.dumps(body).encode(),) for body in bodies]
    return [r.asDict() for r in job.parse(spark.createDataFrame(values, "value BINARY")).collect()]


def test_columns_match_the_migration_and_install_sql():
    table = SQL[SQL.index("(\n") : SQL.index("PRIMARY KEY")]
    assert tuple(re.findall(r"^    `(\w+)`", table, re.M)) == job.COLUMNS
    install = (ROOT / "database/schema/install.sql").read_text(encoding="utf-8")
    assert f"CREATE TABLE `user_interest_scores` {table}" in install
    assert "('tmi_admin.user_interest_scores'," in install


def test_live_counts_equal_the_batch(feed, spark, db):
    """어제까지는 골드, 오늘은 스트리밍으로 센 합이 이틀을 모두 배치로 센 골드와 같다."""
    feed.copies(posts=((1, AUTHOR, "active"), (2, 8, "active"), (3, AUTHOR, "ad")), tags=TAGS)
    fake = "feed0257-0000-4000-8000-000000000001"
    after = [
        shown("by-time", TODAY),
        like(TODAY + seconds(5)),
        shown("short", TODAY + seconds(60), ms=300),
        shown("undone", TODAY + timedelta(hours=1), ms=900),
        like(TODAY + timedelta(hours=1, seconds=1), event_seq=9001),
        like(TODAY + timedelta(hours=1, seconds=2), added=False, event_seq=9002),
        shown("too-late", TODAY + timedelta(hours=2), post_id=2, ms=900),
        message("bookmark.added", TODAY + timedelta(hours=2, minutes=30), post_id=2),
        shown("from-detail", TODAY + timedelta(hours=3), ms=900),
        batch.viewed(
            "detail", TODAY + timedelta(hours=3, seconds=9), from_impression_id="from-detail"
        ),
        shown("again", TODAY + timedelta(hours=3, seconds=60), ms=900),
        like(TODAY + timedelta(hours=3, seconds=90), impression_id="detail", event_seq=9003),
        message(
            "bookmark.added", TODAY + timedelta(hours=3, seconds=91), post_id=1, impression_id="x"
        ),
        shown("commented", TODAY + timedelta(hours=4), post_id=2, ms=900),
        message(
            "comment.created",
            TODAY + timedelta(hours=4, seconds=9),
            post_id=2,
            author_id=ME,
            comment_id=5,
        ),
        shown("followed", TODAY + timedelta(hours=5), post_id=2, ms=900),
        message(
            "follow.created", TODAY + timedelta(hours=5, seconds=9), follower_id=ME, followee_id=8
        ),
        shown("reposted", TODAY + timedelta(hours=5, minutes=30), post_id=2),
        like(TODAY + timedelta(hours=5, minutes=30, seconds=8), post_id=2),
        repost(TODAY + timedelta(hours=5, minutes=30, seconds=9), post_id=2),
        shown("canceled", TODAY + timedelta(hours=5, minutes=40), ms=900),
        repost(TODAY + timedelta(hours=5, minutes=40, seconds=5), event_seq=9004),
        repost(TODAY + timedelta(hours=5, minutes=40, seconds=6), added=False, event_seq=9005),
        shown("hidden", TODAY + timedelta(hours=7)),
        message(
            "post.not_interested",
            TODAY + timedelta(hours=7, seconds=9),
            post_id=1,
            impression_id="hidden",
        ),
        shown("other", TODAY, user_id=900),
        shown("guest", TODAY, user_id=None),
        shown("made-up", TODAY, user_id=9_000_000_001, session_id=fake),
        shown("ad", TODAY, post_id=3),
        shown("page", TODAY, surface="post_detail"),
    ]
    feed.events(shown("a"), shown("b", post_id=2, ms=300), *after)
    feed.run()

    def gold(day) -> dict:
        found = feed.store.read(feed_daily.INTEREST, [day]).collect()
        return {
            (r.user_id, r.interest_type, r.interest_id): (
                r.impression_count,
                r.interested_count,
                float(r.interest_points),
            )
            for r in found
        }

    recent = job.Recent(job.Posts(db))
    rows = rows_of(spark, shown("old"), *after, after[0])  # 어제 것과 두 번 온 것도 들어온다.
    rows.sort(key=lambda row: row["at"])  # write()처럼 시각 순으로 넣는다.
    assert set(recent.add(rows, DAY)) == {ME, 900}
    # 최근 것만 메모리에 둔다.
    assert {s.impression_id for s in recent.seen[ME].values()} == {"hidden"}
    total = gold(DAY)
    for *key, seen, liked, points in recent.counts(recent.users()):
        if key[1] == "post":  # 골드에는 없다. 아래 시험에서 따로 본다.
            continue
        before = total.get(tuple(key), (0, 0, 0))
        total[tuple(key)] = (before[0] + seen, before[1] + liked, before[2] + points)
    assert total == gold(NEXT)


@pytest.mark.parametrize(
    "kinds, visible_ms, point",
    [
        ({"repost"}, 300, 1),
        ({"repost", "like", "bookmark", "comment", "follow"}, 9000, 1),
        ({"repost", "hide"}, 9000, 0),
    ],
)
def test_a_repost_is_one_point_and_never_more(kinds, visible_ms, point):
    assert job.points(kinds, visible_ms) == point


def test_seen_posts_can_be_read_from_days_before_reposts(feed, spark, db, monkeypatch):
    monkeypatch.setattr(job, "utcnow", lambda: TODAY.replace(tzinfo=None))
    feed.events(shown("a"), like(NOON + seconds(5)))
    feed.run()
    for day in (DAY, NEXT):
        if feed.store.has(feed_daily.FACT, day):
            old = feed.store.read(feed_daily.FACT, [day]).drop("is_reposted", "dt")
            feed.store.write(old.localCheckpoint(), feed_daily.FACT, day)
    job.Live(spark, feed.store, db).refresh()
    assert saved(db)[ME, "post", 1]["interested_count"] == 1


@pytest.fixture
def live(feed, spark, db, monkeypatch):
    """골드에서 회원 ME는 여행 태그 10번 중 8번, 글쓴이 전체로는 20번 중 10번 관심을 보였다."""
    monkeypatch.setattr(job, "utcnow", lambda: TODAY.replace(tzinfo=None))
    put(feed, DAY, [("tag", 10, 10, 8), ("tag", 11, 2, 2), ("author", 7, 20, 10)])
    return job.Live(spark, feed.store, db)


def put(feed, day, rows, user=ME) -> None:
    schema = "user_id BIGINT, interest_type STRING, interest_id BIGINT, "
    schema += "impression_count BIGINT, interested_count BIGINT, interest_points DECIMAL(12,2)"
    # 점수를 따로 주지 않으면 관심마다 1점이다.
    full = [(user, *row[:4], Decimal(str(row[4] if len(row) > 4 else row[3]))) for row in rows]
    frame = feed.spark.createDataFrame(full, schema)
    feed.store.write(frame, feed_daily.INTEREST, day)


def test_score_is_the_average_point_minus_the_usual_one(live, db):
    """행동이 없으면 골드 값 그대로다. 3번보다 적게 본 것과 평소와 같은 것은 넣지 않는다."""
    assert live.refresh() == 1
    row = saved(db)[ME, "tag", 10]
    assert (row["impression_count"], row["interested_count"]) == (10, 8)
    assert float(row["score"]) == 0.1  # (8 - 10 * 10/20) / (10 + 20)


def test_a_strong_reaction_beats_only_watching(feed, spark, db, monkeypatch):
    monkeypatch.setattr(job, "utcnow", lambda: TODAY.replace(tzinfo=None))
    # 둘 다 10번 중 5번 관심을 보였지만 여행은 북마크, 바다는 보기만 했다.
    put(feed, DAY, [("tag", 10, 10, 5, 5), ("tag", 11, 10, 5, 1.25), ("author", 7, 20, 10, 6.25)])
    job.Live(spark, feed.store, db).refresh()
    assert float(saved(db)[ME, "tag", 10]["score"]) > 0 > float(saved(db)[ME, "tag", 11]["score"])


def test_a_few_lucky_views_do_not_beat_a_steady_interest(feed, spark, db, monkeypatch):
    monkeypatch.setattr(job, "utcnow", lambda: TODAY.replace(tzinfo=None))
    # 바다는 3번 모두, 여행은 40번 중 30번 관심을 보였다.
    put(feed, DAY, [("tag", 10, 40, 30), ("tag", 11, 3, 3), ("author", 7, 100, 40)])
    job.Live(spark, feed.store, db).refresh()
    steady, lucky = (float(saved(db)[ME, "tag", tag]["score"]) for tag in (10, 11))
    assert steady > lucky > 0


def test_gold_made_before_the_points_can_be_read(live, feed, db):
    old = feed.store.read(feed_daily.INTEREST, [DAY]).drop("interest_points", "dt").cache()
    old.count()
    feed.store.write(old, feed_daily.INTEREST, NEXT)
    assert live.renew() and live.refresh() == 1
    assert float(saved(db)[ME, "tag", 10]["score"]) == 0.025  # (8 - 10 * 10/20) * 0.25 / (10 + 20)


def test_todays_actions_are_added_to_the_gold(live, spark, db):
    live.refresh()
    bodies = [shown(f"t{n}", TODAY + seconds(n * 60), post_id=2, ms=300) for n in range(5)]
    live.write(batches(spark, *bodies), 0)
    row = saved(db)[ME, "tag", 10]
    assert (row["impression_count"], row["interested_count"]) == (15, 8)
    assert float(row["score"]) == pytest.approx((8 - 15 * 10 / 25) / (15 + 20), abs=1e-4)
    live.write(batches(spark, *bodies), 1)  # 같은 이벤트가 또 와도 늘지 않는다.
    assert saved(db)[ME, "tag", 10]["impression_count"] == 15


def test_seen_posts_are_kept_and_only_changed_ones_are_replaced(feed, spark, db, monkeypatch):
    """어제까지 본 글은 노출 표에서, 오늘 본 글은 스트리밍에서 온다."""
    monkeypatch.setattr(job, "utcnow", lambda: TODAY.replace(tzinfo=None))
    feed.copies(posts=((1, AUTHOR, "active"), (2, 8, "active"), (3, AUTHOR, "ad")), tags=TAGS)
    feed.events(shown("a"), like(NOON + seconds(5)), shown("b", NOON + seconds(90), ms=300))
    feed.run()
    live = job.Live(spark, feed.store, db)
    live.day = DAY

    def posts() -> dict:
        rows = saved(db).items()
        return {
            key[2]: (row["impression_count"], row["interested_count"])
            for key, row in rows
            if key[1] == "post"
        }

    live.refresh()
    assert posts() == {1: (2, 1)}
    live.renew = lambda: False
    ad = shown("ad", TODAY, post_id=3)
    live.write(batches(spark, shown("c", TODAY, post_id=2, ms=300), ad), 0)
    assert posts() == {1: (2, 1), 2: (1, 0)}  # 바뀌지 않은 글은 남고 광고는 넣지 않는다.
    live.write(batches(spark, shown("d", TODAY + seconds(60))), 1)
    assert posts() == {1: (3, 2), 2: (1, 0)}


def batches(spark, *bodies):
    values = [(json.dumps(body).encode(),) for body in bodies]
    return job.parse(spark.createDataFrame(values, "value BINARY"))


def test_a_new_gold_replaces_the_actions_it_already_has(live, feed, spark, db):
    bodies = [shown(f"t{n}", TODAY + seconds(n * 60), post_id=2, ms=300) for n in range(5)]
    live.write(batches(spark, *bodies), 0)
    put(feed, NEXT, [("tag", 10, 15, 8), ("author", 7, 20, 10), ("author", 8, 5, 0)])
    live.write(batches(spark, shown("last", TODAY)), 1)
    assert live.day == NEXT and not live.recent.users()
    assert saved(db)[ME, "tag", 10]["impression_count"] == 15


def test_while_the_batch_rewrites_the_gold_the_old_one_is_kept(live, feed, db):
    put(feed, DAY - timedelta(days=1), [("tag", 10, 99, 1), ("author", 7, 99, 50)])
    path = Path(feed.store.path(feed_daily.INTEREST, DAY).removeprefix("file:"))
    for file in path.iterdir():
        file.unlink()
    assert not live.renew() and live.day == DAY
    assert live.refresh() == 1 and saved(db)[ME, "tag", 10]["impression_count"] == 10


def test_withdrawn_members_are_removed(live, db):
    live.refresh()
    with db.begin() as write:
        write.execute(text(f"INSERT INTO tmi.users VALUES ({ME}, 'withdrawn')"))
    assert live.refresh() == 0 and not saved(db)


def test_only_the_strongest_twenty_of_each_kind_are_kept(live, feed, spark, db):
    many = [("tag", 100 + n, 100, n) for n in range(30)]
    put(feed, DAY, [*many, ("author", 7, 100, 50)])
    kept = job.Live(spark, feed.store, db)
    assert kept.refresh() == job.KEPT
    assert {key[2] for key in saved(db)} == {100 + n for n in range(20)}


def test_the_stream_starts_over_every_time(live, feed, spark, db, tmp_path):
    """켤 때마다 처음부터 읽는다. 지난번에 읽은 위치가 남아 있어도 값이 같다."""
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    bodies = [shown(f"t{n}", TODAY + seconds(n * 60), post_id=2, ms=300) for n in range(5)]
    (inbox / "1.txt").write_text("\n".join(map(json.dumps, bodies)), "utf-8")
    for _ in range(2):
        again = job.Live(spark, feed.store, db)
        messages = spark.readStream.text(str(inbox))
        query = job.start(again, messages, (tmp_path / "checkpoint").as_uri())
        try:
            query.processAllAvailable()
        finally:
            query.stop()
        assert saved(db)[ME, "tag", 10]["impression_count"] == 15


def test_settled_actions_do_not_stay_in_memory(live, spark, db):
    """한 시간이 지난 행동은 합계로 줄이고, 뒤에 온 행동은 그 합계에 더한다."""
    hours = [shown(f"h{n}", TODAY + timedelta(hours=n), post_id=2, ms=300) for n in range(4)]
    live.write(batches(spark, *hours), 0)
    assert len(live.recent.seen[ME]) == 1
    late = shown("late", TODAY + timedelta(minutes=5), post_id=2, ms=300)
    live.write(batches(spark, late), 1)  # 늦게 온 노출도 센다.
    assert saved(db)[ME, "tag", 10]["impression_count"] == 15


def test_reads_both_topics_from_the_day_after_the_gold():
    from lake import TOPICS

    assert set(job.TOPICS.split(",")) <= set(TOPICS)
    code = Path(job.__file__).read_text(encoding="utf-8")
    assert 'print("ready", flush=True)' in code  # 설치 스크립트가 기다리는 말
