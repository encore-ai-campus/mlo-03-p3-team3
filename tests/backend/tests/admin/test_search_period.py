"""시간별 검색 통계와 다운로드의 구간 경계 (#448)."""

import pytest
from sqlalchemy import event, text

from tests.helpers import set_user
from tmi_admin.modules.analytics import keywords

URL = "/api/admin/keywords"
CSV = "/api/admin/stats/search/export"
HOUR = {"from": "2026-12-29T16:40:00+09:00", "to": "2026-12-29T17:40:00+09:00"}


@pytest.fixture
def add(staff_client, engine, tmp_path, monkeypatch):
    """테스트 DB에 집계 표를 붙여 실제 조회 SQL을 실행한다. 시각은 UTC."""
    set_user(engine, "tester1", role="analyst")

    @event.listens_for(engine, "connect")
    def attach(connection, _record):
        connection.execute("ATTACH ? AS tmi", (str(engine.url.database),))
        connection.execute("ATTACH ? AS tmi_admin", (str(tmp_path / "analytics.db"),))

    engine.dispose()
    with engine.begin() as db:
        db.execute(
            text("""CREATE TABLE tmi_admin.search_hourly (
            bucket_start,keyword_id,searches,unique_searchers,zero_results,clicks,
            PRIMARY KEY (bucket_start,keyword_id))""")
        )
        db.execute(
            text("""INSERT INTO search_keywords(id,normalized,review_status,first_seen_at)
            VALUES (1,'커피','approved',CURRENT_TIMESTAMP),(2,'차','approved',CURRENT_TIMESTAMP)""")
        )
    monkeypatch.setattr(
        keywords,
        "analytics",
        lambda db, sql, **p: db.execute(text(sql).bindparams(**p)).mappings().all(),
    )

    def insert(at, count, keyword=1):
        with engine.begin() as db:
            db.execute(
                text("INSERT INTO tmi_admin.search_hourly VALUES (:at,:keyword,:n,5,0,0)"),
                {"at": at + ":00.000000", "keyword": keyword, "n": count},
            )

    return insert


def test_keyword_hour_and_csv(staff_client, add):
    add("2026-12-29 06:00", 9)  # 15시
    add("2026-12-29 07:00", 7)  # 16시
    add("2026-12-29 08:00", 5)  # 17시, 진행 중
    for params in (HOUR, {"from": "2026-12-29T07:00:00Z", "to": "2026-12-29T08:00:00Z"}):
        (row,) = staff_client.get(URL, params=params).json()["items"]
        assert (row["volume"], row["before"]) == (7, 9)
        csv = staff_client.get(CSV, params=params).content.decode("utf-8-sig")
        assert csv.splitlines()[1] == "1,7,9,0,0"


@pytest.mark.parametrize(("compare", "day"), [("day_ago", 28), ("week_ago", 22)])
def test_keyword_midnight(staff_client, add, compare, day):
    # 한국 시간 자정 직후에는 전날 23~24시를 전일·전주의 같은 시간대와 비교한다.
    add("2026-12-29 14:00", 15)
    add("2026-12-29 15:00", 27)
    add(f"2026-12-{day} 14:00", 10)
    params = {
        "from": "2026-12-29T23:01:00+09:00",
        "to": "2026-12-30T00:01:00+09:00",
        "compare": compare,
    }
    (row,) = staff_client.get(URL, params=params).json()["items"]
    assert (row["volume"], row["before"], row["rising"]) == (15, 10, True)


def test_missing_comparison_hour_cannot_imply_new_or_rising(staff_client, add):
    params = {"from": "2026-12-29T06:00:00Z", "to": "2026-12-29T08:00:00Z"}
    add("2026-12-29 04:00", 10)
    add("2026-12-29 06:00", 19)
    add("2026-12-29 07:00", 12, 2)
    rows = staff_client.get(URL, params=params).json()["items"]
    assert len(rows) == 2
    for row in rows:
        assert row["before"] is None and row["growth"] is None and not row["rising"]
    add("2026-12-29 05:00", 5)
    rows = staff_client.get(URL, params=params).json()["items"]
    assert [row["before"] for row in rows] == [15, 0]


def test_keyword_partial_hour_is_not_rounded_to_a_full_hour(staff_client, add):
    params = {**HOUR, "from": "2026-12-29T16:55:00+09:00"}
    assert staff_client.get(URL, params=params).status_code == 422
    assert staff_client.get(CSV, params=params).status_code == 422


@pytest.fixture
def quality(add, engine):
    with engine.begin() as db:
        db.execute(
            text("""CREATE TABLE tmi_admin.search_quality_hourly (
            bucket_start,keyword_id,searches,zero_results,clicks,clicked_searches,
            reacted_searches,is_provisional,computed_at,PRIMARY KEY (bucket_start,keyword_id))""")
        )

    def save(hour, searches, empty, clicks, clicked, reacted, provisional=0, keyword=1):
        with engine.begin() as db:
            db.execute(
                text("""REPLACE INTO tmi_admin.search_quality_hourly
                VALUES (:at,:key,:n,:z,:clicks,:clicked,:reacted,:pending,CURRENT_TIMESTAMP)"""),
                {
                    "at": f"2026-12-29 {hour:02}:00:00.000000",
                    "key": keyword,
                    "n": searches,
                    "z": empty,
                    "clicks": clicks,
                    "clicked": clicked,
                    "reacted": reacted,
                    "pending": provisional,
                },
            )

    return save


def test_quality_uses_searches_not_click_count(staff_client, add, quality):
    add("2026-12-29 07:00", 10)
    add("2026-12-29 08:00", 90)
    quality(8, 90, 90, 0, 0, 0, provisional=1)
    for provisional, state in ((1, "provisional"), (0, "final")):
        quality(7, 10, 2, 5, 4, 1, provisional=provisional)
        (row,) = staff_client.get(URL, params=HOUR).json()["items"]
        assert (row["quality_state"], row["clicks"]) == (state, 5)
        assert (row["quality_searches"], row["quality_zero_results"]) == (10, 2)
        assert (row["clicked_searches"], row["reacted_searches"]) == (4, 1)
        assert (row["zero_rate"], row["click_rate"], row["reaction_rate"]) == (20, 50, 25)
    csv = staff_client.get(CSV, params=HOUR).content.decode("utf-8-sig")
    assert csv.splitlines()[1] == "1,10,,0,5"


def test_quality_matches_hour_and_keyword_before_summing(staff_client, add, quality):
    params = {"from": "2026-12-29T06:00:00Z", "to": "2026-12-29T08:00:00Z"}
    add("2026-12-29 06:00", 10)
    add("2026-12-29 07:00", 90)
    quality(6, 10, 2, 5, 4, 1)
    quality(7, 90, 0, 45, 30, 10, keyword=2)
    (partial,) = staff_client.get(URL, params=params).json()["items"]
    assert partial["quality_state"] == "missing"
    assert partial["quality_searches"] is partial["click_rate"] is partial["reaction_rate"] is None
    quality(7, 90, 18, 16, 12, 7, provisional=1)
    (row,) = staff_client.get(URL, params=params).json()["items"]
    assert (row["quality_state"], row["clicks"]) == ("provisional", 21)
    assert (row["zero_rate"], row["click_rate"], row["reaction_rate"]) == (20, 20, 50)


def test_quality_missing_denominator_and_measured_zero(staff_client, add, quality):
    add("2026-12-29 07:00", 10)
    for empty, clicked, click_rate, reaction_rate in (
        (10, 0, None, None),
        (0, 0, 0, None),
        (0, 1, 10, 0),
    ):
        quality(7, 10, empty, clicked, clicked, 0)
        (row,) = staff_client.get(URL, params=HOUR).json()["items"]
        assert row["quality_state"] == "final"
        assert (row["click_rate"], row["reaction_rate"]) == (click_rate, reaction_rate)


def test_unavailable_quality_preserves_rank_and_comparison(staff_client, add):
    # 순위만 설치된 기존 환경에서도 조회할 수 있다.
    add("2026-12-29 06:00", 10)
    add("2026-12-29 07:00", 18)
    (row,) = staff_client.get(URL, params=HOUR).json()["items"]
    assert (row["volume"], row["before"], row["rising"]) == (18, 10, True)
    assert row["quality_state"] == "error"
    assert row["quality_searches"] is row["click_rate"] is row["reaction_rate"] is None


def test_quality_filters_eligibility_before_top_100(staff_client, engine, add, quality):
    add("2026-12-29 07:00", 1000, keyword=1)
    add("2026-12-29 07:00", 900, keyword=2)
    for key in (1, 2):
        quality(7, 500, 0, 300, 200, 100, keyword=key)
    with engine.begin() as db:
        db.execute(text("UPDATE search_keywords SET review_status='pending' WHERE id=1"))
        db.execute(text("UPDATE tmi_admin.search_hourly SET unique_searchers=4 WHERE keyword_id=2"))
        db.execute(
            text("""INSERT INTO search_keywords(id,normalized,review_status,first_seen_at)
            VALUES (:id,:word,'approved',CURRENT_TIMESTAMP)"""),
            [{"id": n, "word": f"검색어{n}"} for n in range(3, 104)],
        )
        db.execute(
            text("""INSERT INTO tmi_admin.search_hourly
            SELECT '2026-12-29 07:00:00.000000',id,id+5,5,0,0 FROM search_keywords WHERE id>=3""")
        )
    rows = staff_client.get(URL, params=HOUR).json()["items"]
    assert [r["word"] for r in rows] == [f"검색어{n}" for n in range(103, 3, -1)]
    assert all(row["quality_state"] == "missing" for row in rows)
    set_user(engine, "tester1", role="operator")
    assert staff_client.get(URL, params=HOUR).status_code == 403
