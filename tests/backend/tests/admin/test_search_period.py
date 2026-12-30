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
