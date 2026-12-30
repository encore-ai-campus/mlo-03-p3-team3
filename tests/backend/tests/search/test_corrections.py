"""정확히 등록한 입력만 제안하고 실제 재검색은 사용자가 결정한다 (#463)."""

from urllib.parse import quote

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from tests.search.test_search import create, search_events
from tmi_sns.core.config import load_settings, settings
from tmi_sns.modules.search.models import SearchKeyword

URL = "/api/search/corrections"


def suggest(client, phrase):
    return client.get(URL, headers={"X-Search-Prefix": quote(phrase, safe="")})


def test_only_explicit_words_and_no_search_events(client, engine, seed, caplog):
    seed("캠핑용품")
    seed("겨울 캠핑")
    seed("휴대폰")
    caplog.clear()
    cases = [
        ("  캠핑욤품 ", "캠핑용품", "typo"),
        ("겨울캠핑", "겨울 캠핑", "spacing"),
        ("핸드폰", "휴대폰", "synonym"),
    ]
    for phrase, word, kind in cases:
        response = suggest(client, phrase)
        assert response.status_code == 200
        assert not response.request.url.query
        assert response.headers["cache-control"] == "no-store"
        assert response.json() == {"items": [{"word": word, "kind": kind}]}
    for phrase in [
        "캠핑용품",
        "배",
        "눈",
        "밤",
        "핸드폰 케이스",
        "캠핑용",
        "겨울 캠프",
        "처음보는말",
    ]:
        assert suggest(client, phrase).json() == {"items": []}
    assert not search_events(caplog)
    with Session(engine) as db:
        assert set(db.scalars(select(SearchKeyword.normalized))) == {
            "캠핑용품",
            "겨울 캠핑",
            "휴대폰",
        }


def test_visibility_sensitive_and_withdrawn(client, engine, seed, monkeypatch):
    from tmi_sns.modules.search.corrections import VERSIONS

    seed("캠핑용품", people=4, hours=(1, 2))
    seed("겨울 캠핑", hours=(25,))
    seed("휴대폰", status="pending")
    seed("벚꽃축제", status="rejected")
    seed("카페 추천", status="excluded")
    seed("주말 나들이")
    seed("위험 010-1234")
    monkeypatch.setitem(VERSIONS["v2"], "금지", ("위험 010-1234", "typo"))
    monkeypatch.setitem(VERSIONS["v2"], "www.site", ("주말 나들이", "typo"))
    for term in ["캠핑욤품", "겨울캠핑", "핸드폰", "벚꽃축재", "카페추전", "금지", "www.site"]:
        assert suggest(client, term).json() == {"items": []}
    assert suggest(client, "주말나들이").json()["items"]
    with engine.begin() as db:
        db.execute(
            update(SearchKeyword)
            .where(SearchKeyword.normalized == "주말 나들이")
            .values(review_status="excluded")
        )
    assert suggest(client, "주말나들이").json() == {"items": []}


def test_preserve_original_on_failure_and_rate_limit(client, auth_client, monkeypatch, caplog):
    original = create(auth_client, title="캠핑욤품")
    monkeypatch.setattr("tmi_sns.modules.search.router.SEARCH_LIMIT", 1)
    caplog.clear()
    assert suggest(client, "캠핑욤품").status_code == 503
    assert suggest(client, "캠핑욤품").status_code == 429
    data = client.get("/api/search", params={"q": "캠핑욤품", "scope": "posts"}).json()
    assert data["q"] == "캠핑욤품" and [item["id"] for item in data["items"]] == [original]
    assert [event["event_type"] for event in search_events(caplog)].count("search.completed") == 1


def test_versions_restore_and_disable(client, seed, monkeypatch):
    seed("휴대폰")
    seed("캠핑용품")
    for version, available in [
        ("v1", False),
        ("v2", True),
        ("v1", False),
        ("off", False),
        ("unknown", False),
    ]:
        monkeypatch.setenv("SEARCH_CORRECTIONS_VERSION", version)
        active = load_settings().search_corrections_version
        monkeypatch.setattr(settings, "search_corrections_version", active)
        assert bool(suggest(client, "핸드폰").json()["items"]) == available
        assert bool(suggest(client, "캠핑욤품").json()["items"]) == (version in {"v1", "v2"})
    assert client.get(URL, headers={"X-Search-Prefix": "%FF"}).status_code == 422
    assert suggest(client, "가" * 51).status_code == 422
