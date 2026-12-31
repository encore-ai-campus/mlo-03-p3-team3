"""추천 피드 채점(#429, transforms/feed_score_check.py). 명단과 기록은 모두 지어낸 값이다.

마지막 시험만 Spark를 쓰고, Spark가 없으면 건너뛴다.
"""

from datetime import date, datetime

import feed_daily
import feed_score_check as job
import pytest

DAY = date(2026, 12, 28)
ON, OFF = "slots-1/dwell-30/interest-50", "slots-1/dwell-30"
ROSTER = """user_id,interest,tags,type
1,여행, 여행 ; Camp ,많이 봄
2,요리,요리,적게 봄
3,게임,,적게 봄
"""


@pytest.fixture
def roster(tmp_path):
    path = tmp_path / "roster.csv"
    path.write_text(ROSTER, encoding="utf-8-sig")  # 엑셀이 저장한 CSV
    return job.read_roster(path)


def test_roster_tags_ignore_case_and_spaces(roster):
    assert roster[1] == (frozenset({"여행", "camp"}), "많이 봄")
    assert roster[3].tags == {"게임"}  # 태그 칸이 비면 관심사 이름을 태그로 쓴다.


@pytest.mark.parametrize(
    "text",
    [
        "user_id,interest\n1,여행\n",  # tags 열이 없다.
        "user_id,interest,tags\n1,여행,여행\n1,요리,요리\n",  # 같은 회원이 두 번
        "user_id,interest,tags\n1,,\n",  # 정답이 없다.
        "user_id,interest,tags\n",  # 회원이 없다.
    ],
)
def test_a_wrong_roster_stops(tmp_path, text):
    path = tmp_path / "roster.csv"
    path.write_text(text, encoding="utf-8")
    with pytest.raises(SystemExit):
        job.read_roster(path)


def row(user, request, post, source="popular", version=ON):
    return job.Served(user, request, post, source, version)


def test_recommended_posts_are_counted_by_setting_type_and_reason(roster):
    tags = {10: {"여행"}, 11: {"바다"}, 12: {"요리"}}
    served = [
        row(1, "a", 10, "discovery"),
        row(1, "a", 10, "discovery"),  # 같은 쪽을 두 번 받아도 한 번이다.
        row(1, "a", 11),
        row(1, "a", 99),  # 태그가 없는 글
        row(2, "b", 11, "following"),  # 관심 글이 하나도 없다.
        row(2, "c", 12, version=OFF),
        row(8, "d", 10),  # 명단에 없는 회원
    ]

    totals, reasons = job.score_served(roster, served, tags)

    assert totals["켬", "전체"] == job.Total(
        members=2, all_members=3, hits=1, posts=4, missed=1, lists=2, crowded=0
    )
    assert totals["켬", "많이 봄"] == job.Total(1, 1, 1, 3, 0, 1, 0)
    assert totals["켬", "적게 봄"] == job.Total(1, 2, 0, 1, 1, 1, 0)
    assert totals["끔", "전체"] == job.Total(1, 3, 1, 1, 0, 1, 0)
    assert reasons["켬", "전체", "popular"] == (0, 2)
    assert reasons["켬", "전체", "discovery"] == (1, 1)
    assert reasons["켬", "전체", "following"] == (0, 1)


def test_a_list_is_crowded_when_one_tag_shows_more_than_four_times(roster):
    tags = {post: {"바다", feed_daily.SOURCE_TAG} for post in range(1, 6)}
    tags |= {post: {feed_daily.SOURCE_TAG} for post in range(6, 11)}  # 주제가 아닌 태그
    served = [row(1, "five", post) for post in range(1, 6)]
    served += [row(1, "four", post) for post in range(1, 5)]
    served += [row(1, "source", post) for post in range(6, 11)]

    totals, _ = job.score_served(roster, served, tags)

    assert (totals["켬", "전체"].lists, totals["켬", "전체"].crowded) == (3, 1)


def test_an_interest_is_found_among_the_top_tags(roster):
    found = {1: ["바다", "camp"], 2: ["바다"]}  # 3번 회원은 계산된 태그가 없다.

    assert job.score_found(roster, found) == {
        "전체": (1, 3),
        "많이 봄": (1, 1),
        "적게 봄": (0, 2),
    }


def test_the_report_reads_the_lake(spark, store, roster):
    from user_interest_live import GOLD

    gold = [
        # 회원 1은 글쓴이 평균(0.25)보다 camp를 높게, 바다를 낮게 봤다. 여행은 두 번만 봤다.
        (1, "author", 7, 8, 2, 2.0),
        (1, "tag", 101, 4, 2, 2.0),
        (1, "tag", 102, 4, 0, 0.0),
        (1, "tag", 103, 2, 2, 2.0),
        (2, "author", 7, 4, 1, 1.0),
        (2, "tag", 102, 4, 1, 1.0),  # 평소와 같다.
        (8, "author", 7, 4, 4, 4.0),
        (8, "tag", 101, 4, 4, 4.0),
    ]
    schema = (
        "user_id BIGINT, interest_type STRING, interest_id BIGINT, "
        "impression_count BIGINT, interested_count BIGINT, interest_points DOUBLE"
    )
    assert tuple(part.split()[0] for part in schema.split(", ")) == GOLD
    store.write(spark.createDataFrame(gold, schema), feed_daily.INTEREST, DAY)
    tags = [(10, 101, " Camp "), (11, 102, "바다"), (12, 103, "여행")]
    store.write(
        spark.createDataFrame(tags, "post_id BIGINT, hashtag_id BIGINT, tag_name STRING"),
        job.HASHTAGS,
        DAY,
    )
    at = datetime(2026, 12, 28, 3)
    pages = [
        ("e1", at, 1, "a", ON, 10, 1, "discovery"),
        ("e1", at, 1, "a", ON, 11, 2, "popular"),
        ("e2", at, 8, "b", ON, 10, 1, "popular"),
    ]
    store.write(
        spark.createDataFrame(
            pages,
            "event_id STRING, occurred_at TIMESTAMP, user_id BIGINT, feed_request_id STRING, "
            "ranker_version STRING, post_id BIGINT, served_position INT, candidate_source STRING",
        ),
        job.SERVED,
        DAY,
    )

    report = job.run(spark, store, roster, date(2026, 12, 27), DAY, top=5, today=DAY)

    assert "| 전체 | 1/3 (33.3%) |" in report
    assert "| 켬 | 전체 | 1/3 | 1/2 (50.0%) | 0/1 (0.0%) | 0/1 (0.0%) |" in report
    assert "| 켬 | 전체 | 발굴 | 1/1 (100.0%) |" in report
    assert "추천 기록이 없는 날: 2026-12-27" in report

    empty = job.run(spark, store, roster, date(2026, 12, 1), date(2026, 12, 2), 5, today=DAY)
    assert "| 전체 | 1/3 (33.3%) |" in empty and "추천 기록이 없어" in empty
