"""검색 API의 Elasticsearch 연동. ES만 모의하고 DB와 API는 실제 경로를 거친다."""

import json
from datetime import datetime
from pathlib import Path

import httpx2
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from tmi_sns.core.config import settings
from tmi_sns.db import elasticsearch
from tmi_sns.main import app
from tmi_sns.modules.posts.models import Post
from tmi_sns.modules.search.es_repository import _query

WHEN = datetime(2026, 1, 1, 0, 0, 0, 123000)
STAMP = 1767225600123


@pytest.fixture
def es_api(engine, monkeypatch):
    requests = []
    replies = []

    def reply(request):
        assert request.method == "POST" and request.url.path == "/posts/_search"
        requests.append(json.loads(request.content))
        return replies.pop(0)

    client = httpx2.Client(base_url="http://es/posts/", transport=httpx2.MockTransport(reply))
    monkeypatch.setattr(settings, "search_backend", "elasticsearch")
    monkeypatch.setattr(elasticsearch, "connect", lambda index, timeout: client)
    with TestClient(app) as api:
        yield api, requests, replies
    assert client.is_closed


def hits(*ids):
    return httpx2.Response(
        200,
        json={
            "timed_out": False,
            "_shards": {"failed": 0},
            "hits": {"hits": [{"_id": str(i), "sort": [STAMP, i]} for i in ids]},
        },
    )


def post(i, title="길고양이", content="본문", status="active", author_id=1):
    return Post(
        id=i, created_at=WHEN, title=title, content=content, author_id=author_id, status=status
    )


def test_query_matches_example():
    example = Path(__file__).resolve().parents[4] / "infra/elasticsearch/queries/posts-latest.json"
    assert _query("고양이", {28, 15}, 101) == json.loads(example.read_text(encoding="utf-8"))


def test_search_after_last_visible_post_and_refill(es_api, engine, auth_client, caplog):
    api, requests, replies = es_api
    with Session(engine) as db:
        db.add_all([post(i) for i in range(1, 104)])
        db.commit()
    # 첫 후보 묶음에는 이미 DB에서 사라진 문서 2건이 있다.
    replies.extend([hits(*range(105, 4, -1)), hits(4, 3, 2, 1), hits(101, 100, 99)])
    params = {"q": "고양이", "scope": "posts", "limit": 2}
    first = api.get("/api/search", params=params).json()
    second = api.get("/api/search", params={**params, "cursor": first["next_cursor"]}).json()
    assert first["counts"]["posts"] == 100 and first["counts_capped"] == ["posts"]
    assert second["counts"]["posts"] is None
    assert [p["id"] for p in first["items"] + second["items"]] == [103, 102, 101, 100]
    assert requests[1]["search_after"] == [STAMP, 5]
    assert requests[2]["search_after"] == [STAMP, 102]
    events = [json.loads(r.getMessage()) for r in caplog.records if r.name == "app.events"]
    searches = [e for e in events if e["event_type"] == "search.completed"]
    assert [e["payload"]["search_id"] for e in searches] == [first["search_id"]]


def test_all_rechecks_visibility_and_current_text(
    es_api, auth_client, other_client, engine, caplog
):
    api, requests, replies = es_api
    assert auth_client.put("/api/users/tester2/block").is_success
    api.cookies.update(auth_client.cookies)
    with Session(engine) as db:
        db.add_all(
            [
                post(1, title="다른 제목", content="고양이카페"),
                post(2, title="수정된 글"),
                post(3, status="hidden"),
                post(4, status="deleted"),
                post(5, author_id=2),
                post(6),  # 아직 색인되지 않은 게시물
                post(7, status="ad"),
            ]
        )
        db.commit()
    replies.append(hits(7, 5, 4, 3, 2, 1))
    body = api.get("/api/search", params={"q": " 고양이 "}).json()
    assert body["counts"]["posts"] == 1
    assert [p["id"] for p in body["sections"]["posts"]] == [1]
    assert requests == [_query("고양이", {2}, 101)]
    events = [json.loads(r.getMessage()) for r in caplog.records if r.name == "app.events"]
    [page] = [e for e in events if e["event_type"] == "search.served"]
    assert page["payload"]["post_ids"] == [1]


def test_popular_uses_existing_ranking_and_cursor(es_api, engine, auth_client):
    api, requests, replies = es_api
    with Session(engine) as db:
        db.add_all([post(1), post(2, title="사진", content="고양이")])
        db.commit()
    replies.append(hits(2, 1))
    params = {"scope": "posts", "q": "고양이", "sort": "popular", "limit": 1}
    first = api.get("/api/search", params=params).json()
    second = api.get("/api/search", params={**params, "cursor": first["next_cursor"]}).json()
    assert [p["id"] for p in first["items"] + second["items"]] == [1, 2]
    assert requests == [_query("고양이", set(), 200)]


def test_search_without_es_call(es_api, engine, auth_client):
    api, requests, _ = es_api
    with Session(engine) as db:
        db.add(post(1))
        db.commit()
    for scope, q in [("posts", "고"), ("users", "tester"), ("tags", "고양이")]:
        result = api.get("/api/search", params={"q": q, "scope": scope}).json()
        assert result["counts"][scope] == (0 if scope == "tags" else 1)
    params = {"scope": "posts", "q": "고양이", "cursor": "bad"}
    assert api.get("/api/search", params=params).status_code == 422
    assert requests == []


@pytest.mark.parametrize("failure", ["timeout", "partial", "http", "malformed"])
def test_es_errors_are_not_empty_results(es_api, caplog, failure):
    api, _, replies = es_api
    data = hits().json()
    if failure == "timeout":
        data["timed_out"] = True
    if failure == "partial":
        data["_shards"]["failed"] = 1
    if failure == "malformed":
        data["hits"]["hits"] = [{"_id": "2", "sort": [STAMP, 1]}]
    replies.append(httpx2.Response(500 if failure == "http" else 200, json=data))
    assert api.get("/api/search", params={"q": "고양이", "scope": "posts"}).status_code == 503
    assert "search.completed" not in caplog.text
