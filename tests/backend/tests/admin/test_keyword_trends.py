"""TR02 시간·일 자료의 자정 경계, 출처, 실패, 승인과 고유 인원."""

from datetime import datetime, timedelta

import pytest
from sqlalchemy import event, text
from sqlalchemy.orm import Session

from tests.helpers import set_user
from tmi_admin.modules.analytics.models import SearchRankHourly
from tmi_admin.modules.posts.models import Hashtag
from tmi_admin.modules.search.models import SearchKeyword
from tmi_admin.modules.trends import keywords
from tmi_admin.modules.trends.models import ContentTagHourly

URL = "/api/admin/trends/keywords"
START = datetime(2026, 12, 27, 15)
H = timedelta(hours=1)
PARAMS = {"from": "2026-12-28T00:00:00+09:00", "to": "2026-12-28T02:00:00+09:00"}


@pytest.fixture
def sources(engine, monkeypatch, tmp_path, staff_client):
    assert staff_client.get(URL, params=PARAMS).status_code == 403
    set_user(engine, "tester1", role="analyst")
    monkeypatch.setattr(keywords, "utcnow", lambda: START + 48 * H)
    with Session(engine) as s:
        for key, term in enumerate(["풋살", "농구", "탁구", "a@test", "승인전"], 1):
            status = "approved" if key != 5 else "pending"
            s.add(SearchKeyword(id=key, normalized=term, review_status=status))
            s.add(Hashtag(id=key, name=term, display_name=term, review_status=status))
        s.commit()
    with Session(engine) as s:
        for offset, rows in [
            (-1, [[1, 10, 5], [2, 9, 4]]),
            (0, [[1, 15, 6], [2, 10, 5], [3, 8, 4], [4, 10, 7], [5, 12, 5]]),
            (1, []),
            (2, [[1, 100, 10]]),
        ]:
            at = START + offset * H
            stamp = {
                "bucket_start": at,
                "computed_at": at + H + timedelta(minutes=2),
                "is_provisional": True,
            }
            # 마지막 시간은 일부 수치가 있어도 처리 표지가 없다.
            if offset != 2:
                rows.append([0, 0, 0])
            for key, n, people in rows:
                s.add(
                    SearchRankHourly(**stamp, keyword_id=key, searches=n, unique_searchers=people)
                )
                if key == 0 or people >= 5:
                    s.add(ContentTagHourly(**stamp, tag_id=key, posts=n, unique_authors=people))
        s.commit()
    return tmp_path


def test_source_threshold_and_status(admin_client, staff_client, sources, engine):
    assert admin_client.get(URL, params=PARAMS).status_code == 401
    response = staff_client.get(URL, params=PARAMS)
    assert response.status_code == 200 and "no-store" in response.headers["cache-control"]
    data = response.json()
    assert data["freshness"]["state"] == "provisional"
    assert data["freshness"]["lag_seconds"] == 0
    assert data["items"] == []
    assert [s["visible_terms"] for s in data["series"]] == [2, 0, 2, 0]
    for bucket in data["series"][::2]:
        first, protected = bucket["items"]
        assert (
            first["term"] == "풋살" and first["status"] == "rising" and first["growth_rate"] == 0.5
        )
        assert protected["term"] == "농구" and protected["status"] == "insufficient"
        assert protected["growth_rate"] is None
    with Session(engine) as s:
        s.get(SearchKeyword, 1).review_status = "excluded"
        s.commit()
    one = staff_client.get(
        URL, params={**PARAMS, "source": "search", "sort": "tfidf", "limit": 1}
    ).json()
    assert one["series"][0]["items"][0]["term"] == "농구"
    assert "풋살" not in str(one)
    assert staff_client.get(URL, params={**PARAMS, "limit": 101}).status_code == 422


def test_delay_input_error_and_missing_hour(staff_client, sources, engine):
    params = {**PARAMS, "source": "content", "to": "2026-12-28T03:00:00+09:00"}
    data = staff_client.get(URL, params=params).json()
    assert data["freshness"]["state"] == "partial" and data["freshness"]["lag_seconds"] == 3600
    assert [s["visible_terms"] for s in data["series"]] == [2, 0, None]
    with Session(engine) as db:
        db.get(ContentTagHourly, (START, 1)).computed_at = START
        db.commit()
    data = staff_client.get(URL, params=params).json()
    assert data["freshness"]["state"] == "error"
    assert all(s["visible_terms"] is None for s in data["series"])


def test_midnight_day_and_failed_retry(staff_client, sources, engine):
    @event.listens_for(engine, "connect")
    def attach(conn, record):
        conn.execute("ATTACH ? AS tmi_admin", (str(sources / "analytics.db"),))

    engine.dispose()
    with engine.begin() as db:
        db.execute(
            text("""CREATE TABLE tmi_admin.pipeline_runs
                         (id INTEGER PRIMARY KEY,job,partition_dt,status,ended_at)""")
        )
        db.execute(
            text("""CREATE TABLE tmi_admin.trend_keywords_hourly
            (bucket_start,term,doc_count,unique_authors,tfidf_score,is_provisional,source)""")
        )
        db.execute(
            text("""INSERT INTO tmi_admin.pipeline_runs VALUES
            (1,'trend_daily','2026-12-28','success','2026-12-28 16:00:00')""")
        )
        db.execute(
            text("""INSERT INTO tmi_admin.trend_keywords_hourly VALUES
            ('2026-12-27 15:00:00','풋살',100,17,101,0,'content'),
            ('2026-12-27 15:00:00','승인전',200,50,230,0,'content')""")
        )
    day = {**PARAMS, "source": "content", "to": "2026-12-29T00:00:00+09:00", "granularity": "day"}
    data = staff_client.get(URL, params=day).json()
    assert data["freshness"]["state"] == "final"
    assert [r["doc_count"] for r in data["items"]] == [100]
    assert staff_client.get(URL, params=PARAMS).json()["series"][0]["items"][0]["doc_count"] == 15
    with engine.begin() as db:
        db.execute(
            text("""INSERT INTO tmi_admin.pipeline_runs VALUES
            (2,'trend_daily','2026-12-28','failed',NULL)""")
        )
    data = staff_client.get(URL, params=day).json()
    assert data["freshness"]["state"] == "error" and data["items"] == []
