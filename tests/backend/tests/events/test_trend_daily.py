"""하루 트렌드 (transforms/trend_daily.py). 일별 점수와 저장, 시간별 집계와의 일관성을 본다."""

import json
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


@pytest.mark.parametrize("hour", [0, 5, 23])
def test_the_days_compared_do_not_depend_on_when_it_runs(hour):
    now = trend.bounds(DAY)[1].replace(tzinfo=None) + timedelta(hours=hour, minutes=50)
    assert all(trend.readable(day, now) for day in [DAY, *PAST])


def test_day_matches_hourly_search_population_and_kst_boundary(spark):
    def event(key, minute, scope="posts", user=1):
        return (
            trend.ACTIVITY,
            json.dumps(
                {
                    "event_id": f"e{key}",
                    "event_type": "search.completed",
                    "schema_version": 1,
                    "occurred_at": (trend.bounds(DAY)[0] + timedelta(minutes=minute)).isoformat(),
                    "payload": {
                        "search_id": f"s{key}",
                        "keyword_id": 71,
                        "scope": scope,
                        "user_id": user,
                    },
                }
            ),
        )

    records = [
        event(1, -1),
        event(2, 0),
        event(2, 0),
        event(3, 0, "tags"),
        event(4, 60, "all"),
        event(5, 61, "users"),
        event(6, 61, user=9_000_000_000),
        event(7, 62, user=None),
        event(8, 1439, user=2),
        event(9, 1440),
    ]
    frame = spark.createDataFrame(records, "topic STRING, value STRING")
    assert trend.per_day(trend.searches_of(frame, DAY, DAY)) == {DAY: {71: (3, 2)}}


def test_day_keeps_one_tag_per_public_post(spark):
    def event(key, version=1, status="active"):
        return (
            trend.POSTS,
            json.dumps(
                {
                    "payload": {
                        "post_id": key,
                        "author_id": 10,
                        "version": version,
                        "status": status,
                        "created_at": trend.bounds(DAY)[0].isoformat(),
                        "tags": ["여행", "여행", "공원"],
                    }
                }
            ),
        )

    records = [event(1), event(2), event(3), event(3, 2, "hidden")]
    frame = spark.createDataFrame(records, "topic STRING, value STRING")
    posts = trend.posts_of(frame, DAY, DAY).collect()
    assert len(posts) == 2
    assert all(sorted(p.tags) == ["공원", "여행"] for p in posts)
