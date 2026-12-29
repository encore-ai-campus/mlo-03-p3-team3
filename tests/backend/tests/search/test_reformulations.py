"""개인 이력과 분리된 공개 재검색 제안."""

from datetime import date, datetime, timedelta
from urllib.parse import quote

import pytest
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from tests.search.test_search import search_events
from tmi_sns.modules.search.models import SearchKeyword, SearchReformulationDaily

URL = "/api/search/reformulations"
DAY = date(2026, 12, 28)


def ask(client, word="커피"):
    return client.get(URL, headers={"X-Search-Prefix": quote(word, safe="")})


@pytest.fixture
def snapshot(engine, monkeypatch):
    monkeypatch.setattr(
        "tmi_sns.modules.search.reformulations.utcnow", lambda: datetime(2026, 12, 28, 15)
    )
    with Session(engine) as db:
        for i, word in enumerate(
            (
                "커피",
                "카페",
                "라떼",
                "원두",
                "찻집",
                "차",
                "거절",
                "제외",
                "아직",
                "전화１.２3 4(5)６7",
                "메일＠mail",
                "#태그",
            ),
            1,
        ):
            status = {7: "rejected", 8: "excluded", 9: "pending"}.get(i, "approved")
            db.add(SearchKeyword(id=i, normalized=word, review_status=status))
        db.commit()

    def write(pairs, day=DAY):
        with Session(engine) as db:
            for start, choices in pairs.items():
                for target, count in choices.items():
                    db.add(
                        SearchReformulationDaily(
                            day=day,
                            keyword_id=start,
                            requery_keyword_id=target,
                            unique_searchers=count,
                            computed_at=datetime(2026, 12, 28, 15),
                        )
                    )
            db.commit()

    return write


def test_schema_rejects_small_or_invalid_pairs(snapshot):
    for pairs in ({1: {1: 5}}, {0: {1: 5}}, {1: {0: 5}}, {1: {2: 4}}):
        with pytest.raises(IntegrityError):
            snapshot(pairs)


def test_public_pairs_are_directional_and_checked_at_read_time(client, engine, snapshot):
    snapshot({1: {2: 5, 3: 8, 4: 8, 5: 6, **{n: 99 for n in range(7, 14)}}})
    response = ask(client, "  커피  ")
    assert response.json() == {"items": ["라떼", "원두", "찻집"]}
    assert not response.request.url.query
    assert response.headers["cache-control"] == "no-store"
    assert ask(client, "카페").json() == {"items": []}
    for keyword, items in [(3, ["원두", "찻집", "카페"]), (1, [])]:
        with engine.begin() as db:
            db.execute(
                update(SearchKeyword)
                .where(SearchKeyword.id == keyword)
                .values(review_status="excluded")
            )
        assert ask(client).json() == {"items": items}


def test_wrong_day_or_unavailable_table_is_empty(client, engine, snapshot):
    snapshot({1: {2: 5}}, DAY - timedelta(days=1))
    snapshot({1: {2: 5}}, DAY + timedelta(days=1))
    assert ask(client).json() == {"items": []}
    snapshot({1: {2: 5}})
    assert ask(client).json() == {"items": ["카페"]}
    SearchReformulationDaily.__table__.drop(engine)
    assert ask(client).json() == {"items": []}
    assert client.get("/api/search", params={"q": "커피"}).status_code == 200


def test_no_event_before_selection_and_separate_rate_limit(
    auth_client, engine, snapshot, caplog, monkeypatch
):
    snapshot({1: {2: 5}, 11: {2: 9}})
    assert ask(auth_client, "메일@MAIL").json() == {"items": []}
    assert ask(auth_client, "누락").json() == {"items": []}
    assert ask(auth_client, " ").status_code == 422
    assert auth_client.get(URL, headers={"X-Search-Prefix": "%ff"}).status_code == 422
    monkeypatch.setattr("tmi_sns.modules.search.router.SEARCH_LIMIT", 5)
    caplog.clear()
    assert ask(auth_client).json() == {"items": ["카페"]}
    assert ask(auth_client).status_code == 429
    assert not search_events(caplog)
    with Session(engine) as db:
        assert not db.scalar(select(SearchKeyword.id).where(SearchKeyword.normalized == "누락"))
    assert auth_client.get("/api/search", params={"q": "카페"}).status_code == 200
    assert [e["event_type"] for e in search_events(caplog)].count("search.completed") == 1
