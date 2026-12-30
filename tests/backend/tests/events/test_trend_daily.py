"""하루 트렌드 (transforms/trend_daily.py). 일별 점수와 저장, 시간별 집계와의 일관성을 본다."""

from datetime import date, timedelta
from math import log

import pytest
import trend_daily as trend
from sqlalchemy import text

from tests.batch import columns, make, rows

DAY = date(2026, 12, 27)
PAST = [DAY - timedelta(days=back) for back in range(1, trend.BASELINE + 1)]
KEYS = {
    trend.KEYWORDS: "bucket_start, source, term COLLATE NOCASE",
    trend.PAIRS: "day, term_a, term_b",
}


@pytest.fixture
def db(split_db):
    engine = split_db("tmi", "tmi_admin")
    with engine.begin() as connection:
        make(connection, "tmi.search_keywords", "id INTEGER, normalized, review_status")
        for table, key in KEYS.items():
            listed = ", ".join(columns(table)).replace(", term,", ", term COLLATE NOCASE,")
            make(connection, f"tmi_admin.{table}", listed, key)
    return engine


def scored(today: dict, *before: dict) -> dict[str, dict]:
    counts = {DAY: today} | dict(zip(PAST, before, strict=False))
    return {row["term"]: row for row in trend.scores("content", DAY, counts, PAST)}


def test_every_column_of_the_installed_tables_is_filled():
    assert list(trend.KEYWORD_COLUMNS) == columns(trend.KEYWORDS)
    assert list(trend.PAIR_COLUMNS) == columns(trend.PAIRS)


def test_words_of_a_few_people_and_private_ones_are_not_kept():
    today = {
        "러닝": (9, 5),
        "한 사람": (90, 4),
        "010-1234-5678": (9, 9),
        "01012345678번": (9, 9),
        "me@tmi.test": (9, 9),
        "2026": (9, 9),
        "2026-12-27": (9, 9),
    }
    assert set(scored(today)) == {"러닝", "2026"}


def test_growth_needs_enough_of_the_day_before():
    today = {"늘었다": (30, 9), "줄었다": (5, 5), "적었다": (30, 9), "처음": (30, 9)}
    found = scored(today, {"늘었다": (10, 5), "줄었다": (20, 9), "적었다": (9, 9)})
    assert {term: row["growth_rate"] for term, row in found.items()} == {
        "늘었다": 2,
        "줄었다": -0.75,
        "적었다": None,
        "처음": None,
    }


@pytest.mark.parametrize("people, expected", [(1, None), (4, None), (5, 0.7), (None, None)])
def test_growth_protects_previous_searchers(people, expected):
    counts = {DAY: {"러닝": (17, 5)}, PAST[0]: {"러닝": (10, people)}}
    (row,) = trend.scores("search", DAY, counts, PAST)
    assert row["growth_rate"] == expected


def test_words_seen_every_day_score_lower_than_new_ones():
    daily = {"일상": (10, 9)}
    found = scored({"일상": (10, 9), "첫눈": (10, 9)}, *[daily] * len(PAST))
    assert found["일상"]["tfidf_score"] == 10
    assert found["첫눈"]["tfidf_score"] == pytest.approx(10 * (log(1 + len(PAST)) + 1))


def test_pairs_are_kept_once_and_only_between_kept_words():
    tagged = [["러닝", "한강"]] * 3 + [["한강", "러닝", "비밀"]] + [["한강", "야식"]] * 2 + [[]] * 4
    (pair,) = trend.pairs(DAY, tagged, {"러닝", "한강", "야식"})
    assert (pair["term_a"], pair["term_b"], pair["co_docs"]) == ("러닝", "한강", 4)
    assert pair["pmi"] == pytest.approx(log(4 * 10 / (4 * 6)))


def test_rejected_search_words_are_left_out(db):
    with db.begin() as connection:
        connection.execute(
            text("INSERT INTO tmi.search_keywords VALUES (:id, :word, :status)"),
            [
                {"id": 1, "word": "러닝", "status": "pending"},
                {"id": 2, "word": "나쁜 말", "status": "rejected"},
                {"id": 3, "word": "뺀 말", "status": "excluded"},
                {"id": 1500, "word": "한강", "status": "approved"},
            ],
        )
    assert trend.names(db, range(1, 1501)) == {1: "러닝", 1500: "한강"}


def test_a_day_is_replaced_and_look_alike_words_do_not_stop_it(db):
    counts = {DAY: {"cafe": (6, 5), "CAFE": (8, 5), "러닝": (7, 5)}}
    keywords = trend.scores("content", DAY, counts, PAST)
    pair = {"day": DAY, "term_a": "a", "term_b": "b", "co_docs": 3, "pmi": 1.0}
    trend.save(db, DAY, keywords, [pair])
    assert {row["term"] for row in rows(db, trend.KEYWORDS)} == {"CAFE", "러닝"}
    trend.save(db, DAY, [row for row in keywords if row["term"] == "러닝"], [])
    assert [row["term"] for row in rows(db, trend.KEYWORDS)] == ["러닝"]
    assert not rows(db, trend.PAIRS)


def test_day_matches_hourly_search_population_and_kst_boundary(spark, store):
    def search(key, minute, scope="posts", user=1):
        return (f"s{key}", trend.bounds(DAY)[0] + timedelta(minutes=minute), user, 71, scope)

    records = [
        search(1, -1),
        search(2, 0),
        search(2, 0),
        search(3, 0, "tags"),
        search(4, 60, "all"),
        search(5, 61, "users"),
        search(6, 61, user=9_000_000_000),
        search(7, 62, user=None),
        search(8, 1439, user=2),
        search(9, 1440),
    ]
    schema = (
        "search_id STRING, occurred_at TIMESTAMP, user_id BIGINT, keyword_id BIGINT, "
        "search_scope STRING"
    )
    store.write(spark.createDataFrame(records, schema), "clean/searches", DAY)
    assert trend.per_day(trend.searches_of(store, [DAY])) == {DAY: {71: (3, 2)}}


def test_day_keeps_one_tag_per_public_post(spark, store, monkeypatch):
    monkeypatch.setattr(trend, "yesterday", lambda: DAY)
    created = trend.bounds(DAY)[0]
    changes = [("a", 1, 1, "active"), ("b", 2, 1, "active"), ("c", 3, 1, "active")]
    changes += [("d", 3, 2, "hidden"), ("e", 4, 1, "active")]
    frame = spark.createDataFrame(
        [(*change, 10, created) for change in changes],
        "event_id STRING, post_id BIGINT, content_version INT, post_status STRING, "
        "author_id BIGINT, post_created_at TIMESTAMP",
    )
    store.write(frame, "clean/post_changes", DAY)
    tags = [(event, tag) for event in "abc" for tag in ("여행", "공원")]
    tags = spark.createDataFrame(tags, "event_id STRING, tag_name STRING")
    store.write(tags, "clean/post_change_tags", DAY)
    posts = trend.posts_of(store, DAY, DAY).collect()
    # 태그가 없는 글도 함께 달린 정도(pmi)의 분모에는 들어간다.
    assert sorted(sorted(post.tags) for post in posts) == [[], ["공원", "여행"], ["공원", "여행"]]
