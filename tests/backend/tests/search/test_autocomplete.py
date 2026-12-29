from datetime import timedelta
from urllib.parse import quote

import pytest
from sqlalchemy import event, select, text, update
from sqlalchemy.orm import Session

from tests.search.test_search import search_events
from tmi_sns.db.base import utcnow
from tmi_sns.modules.search.models import SearchKeyword

URL = "/api/search/autocomplete"


def complete(client, prefix):
    return client.get(URL, headers={"X-Search-Prefix": quote(prefix, safe="")})


@pytest.fixture
def seed(engine, tmp_path):
    @event.listens_for(engine, "connect")
    def attach(connection, _):
        connection.execute("ATTACH ? AS tmi_admin", (str(tmp_path / "analytics.db"),))

    engine.dispose()
    with engine.begin() as db:
        db.execute(
            text("""CREATE TABLE tmi_admin.search_hourly (
                bucket_start DATETIME, keyword_id INTEGER, searches INTEGER,
                unique_searchers INTEGER, PRIMARY KEY (bucket_start, keyword_id))""")
        )

    hour = utcnow().replace(minute=0, second=0, microsecond=0)

    def add(word, *, status="approved", searches=10, people=5, hours=(1,)):
        with Session(engine) as session:
            keyword = SearchKeyword(normalized=word, review_status=status)
            session.add(keyword)
            session.flush()
            for ago in hours:
                session.execute(
                    text("INSERT INTO tmi_admin.search_hourly VALUES (:bucket, :key, :n, :people)"),
                    {
                        "bucket": (hour - timedelta(hours=ago)).isoformat(" ", "microseconds"),
                        "key": keyword.id,
                        "n": searches,
                        "people": people,
                    },
                )
            session.commit()

    return add


def test_only_reviewed_and_public_hourly_samples(client, engine, seed):
    seed("카페 추천", hours=(24,))
    seed("카페", searches=11)
    seed("카페두번", people=4, hours=(1, 2))
    seed("카페예전", hours=(25,))
    seed("카페지금", hours=(0,))
    seed("카페누락", hours=())
    for status in ("pending", "rejected", "excluded"):
        seed("카페" + status, status=status)
    for suffix in ("@mail", "010-1234", "1 (2) 3.4‐5–67", "www.site", "https://site"):
        seed("카페" + suffix, searches=100)

    response = complete(client, "카")
    assert not response.request.url.query
    assert response.headers["cache-control"] == "no-store"
    assert response.json() == {"items": ["카페", "카페 추천"]}

    with engine.begin() as db:
        db.execute(
            update(SearchKeyword)
            .where(SearchKeyword.normalized == "카페")
            .values(review_status="excluded")
        )
    assert complete(client, "카").json() == {"items": ["카페 추천"]}


def test_prefix_is_normalized_literal_and_limited(client, seed):
    for i in range(7):
        seed(f"tea 10%_/{i}", searches=10 + i)
    for other in ("tea 100a/1", "tea 10%a/1", "hot tea 10%_/1"):
        seed(other, searches=100)
    response = complete(client, "  ＴeA   10%_/  ")
    assert response.json() == {"items": [f"tea 10%_/{i}" for i in (6, 5, 4, 3, 2)]}
    assert complete(client, "  ").status_code == 422
    assert complete(client, "x" * 51).status_code == 422
    assert client.get(URL, headers={"X-Search-Prefix": "%ff"}).status_code == 422


def test_no_tracking_or_shared_rate_limit(auth_client, engine, seed, caplog, monkeypatch):
    monkeypatch.setattr("tmi_sns.modules.search.router.SEARCH_LIMIT", 1)
    seed("바다")
    caplog.clear()
    assert complete(auth_client, "바").json() == {"items": ["바다"]}
    assert complete(auth_client, "바").status_code == 429
    people = auth_client.get("/api/search", params={"q": "te", "scope": "users", "suggest": True})
    assert people.status_code == 200
    assert not [r for r in caplog.records if r.name == "app.events"]
    with Session(engine) as db:
        assert db.scalars(select(SearchKeyword.normalized)).all() == ["바다"]
    assert auth_client.get("/api/search", params={"q": "바다"}).status_code == 200
    assert [e["event_type"] for e in search_events(caplog)].count("search.completed") == 1


def test_missing_analytics_does_not_block_search(client):
    assert complete(client, "커피").status_code == 503
    assert client.get("/api/search", params={"q": "커피"}).status_code == 200
