"""글감은 광고·검색 통계와 분리하고 공개할 때마다 최신 심사를 확인한다."""

from datetime import timedelta

import pytest
from sqlalchemy import text, update
from sqlalchemy.orm import Session

from tests.search.test_search import create, search_events
from tmi_admin.modules.trends.models import TrendTopic
from tmi_sns.db.base import utcnow
from tmi_sns.modules.search.models import SearchKeyword

URL = "/api/trends/topics"


@pytest.fixture
def topic(engine):

    def make(label, status="approved", *, review="approved", days=1, score=5, **details):
        with Session(engine) as db:
            key = db.scalar(
                text("SELECT id FROM search_keywords WHERE normalized=:v"), {"v": label}
            )
            if not key:
                word = SearchKeyword(normalized=label, review_status=review)
                db.add(word)
                db.flush()
                key = word.id
            now = utcnow()
            row = TrendTopic(
                label=label,
                period_start=(now + timedelta(hours=9)).date() - timedelta(days=days),
                period="day",
                score=score,
                review_status=status,
                keywords={
                    "source": "keyword_gap_daily",
                    "active": 1,
                    "keyword_id": key,
                    "search_count": 25,
                    "content_state": "available",
                    "post_count": 5,
                }
                | details,
                computed_at=now,
            )
            db.add(row)
            db.commit()
            return row.id

    return make


def test_review_filters_ranking_and_public_fields(topic, client, caplog):
    for state in ("held", "rejected", "pending"):
        topic(state, state, score=100)
    topic("승인취소", review="excluded", score=100)
    topic("전화 010 1234", score=100)
    topic("비활성", active=0, score=100)
    topic("표본보호", content_state="protected", score=100)
    topic("정보없음", content_state="missing", score=100)
    topic("검색부족", search_count=4, score=100)
    topic("다른원천", source="not_search", score=100)
    topic("아직집계중", days=0, score=100)
    topic("밤하늘", score=15)
    topic("밤하늘", score=16)
    empty = topic("꽃길", score=20, content_state="empty", post_count=0)
    for n in range(6):
        topic("주제" + str(n), score=n + 1)
    caplog.clear()
    res = client.get(URL)
    assert res.status_code == 200
    assert res.headers["cache-control"] == "no-store"
    body = res.json()
    assert [i["label"] for i in body["items"]] == ["꽃길", "밤하늘", "주제5", "주제4", "주제3"]
    assert body["items"][0] == dict(id=empty, label="꽃길", keywords=["꽃길"], post_count=0)
    assert body["computed_at"].endswith("Z")
    assert not search_events(caplog)
    assert client.get(URL, params={"period": "month"}).status_code == 422


def test_withdrawals_hide_old_week_entries_and_related_posts(topic, client, engine):
    topic("오래전", days=8)
    old = topic("보류", days=3)
    topic("보류", "held")
    topic("어제전", days=2)
    current = topic("햇살")
    assert [row["label"] for row in client.get(URL).json()["items"]] == ["햇살"]
    assert {row["label"] for row in client.get(URL + "?period=week").json()["items"]} == {
        "햇살",
        "어제전",
    }
    assert client.get(f"{URL}/{old}/posts").status_code == 404
    with engine.begin() as db:
        db.execute(
            update(SearchKeyword)
            .where(SearchKeyword.normalized == "햇살")
            .values(review_status="excluded")
        )
    assert client.get(URL).json() == {"items": [], "computed_at": None}
    assert client.get(f"{URL}/{current}/posts").status_code == 404


def test_topic_post_visibility_rechecked(topic, auth_client, other_client, engine):
    key = topic("도심")
    mine = create(auth_client, tags=["도심"])
    create(other_client, tags=["도심"])
    auth_client.put("/api/users/tester2/block")
    url = f"{URL}/{key}/posts"
    assert [i["id"] for i in auth_client.get(url).json()["items"]] == [mine]
    with engine.begin() as db:
        db.execute(update(TrendTopic).where(TrendTopic.id == key).values(review_status="held"))
    assert auth_client.get(URL).json()["items"] == []
    assert auth_client.get(url).status_code == 404
