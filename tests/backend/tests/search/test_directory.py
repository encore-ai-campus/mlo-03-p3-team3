"""#412 회원·태그 검색. 실제 DB와 API를 쓰고 ES 응답과 Kafka 전달 순서만 제어한다."""

import json

import httpx2
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import update
from sqlalchemy.orm import Session

from tests.search.test_elasticsearch import WHEN, hits
from tests.search.test_search import create, search
from tmi_sns.core.config import settings
from tmi_sns.db import elasticsearch
from tmi_sns.main import app
from tmi_sns.modules.accounts.models import Profile, User
from tmi_sns.modules.posts.models import Hashtag, Post
from tmi_sns.modules.search import directory


def result(*ids):
    return {
        "timed_out": False,
        "_shards": {"failed": 0},
        "hits": {
            "total": {"value": len(ids), "relation": "eq"},
            "hits": [{"_id": i} for i in ids],
        },
    }


@pytest.fixture
def directory_api(engine, monkeypatch):
    candidates = {"user": [], "tag": []}
    requests = []

    def respond(request):
        if request.url.path == "/proxy/posts/_search":
            return hits()
        assert request.url.path == "/proxy/tmi-directory/_search"
        kind_filter, query = json.loads(request.content)["query"]["bool"]["filter"]
        kind = kind_filter["term"]["kind"]
        requests.append(query)
        return httpx2.Response(200, json=result(*(f"{kind}:{i}" for i in candidates[kind])))

    client = httpx2.Client(
        base_url="http://es/proxy/posts/", transport=httpx2.MockTransport(respond)
    )
    monkeypatch.setattr(settings, "search_backend", "elasticsearch")
    monkeypatch.setattr(settings, "search_directory_enabled", True)
    monkeypatch.setattr(elasticsearch, "connect", lambda index, timeout: client)
    with TestClient(app) as api:
        yield api, candidates, requests


def test_users_cap_and_cursor_are_applied_after_database_checks(directory_api, engine):
    api, candidates, requests = directory_api
    with Session(engine) as db:
        db.add_all(
            User(
                id=i,
                handle=f"member{i}",
                email=f"member{i}@example.com",
                password_hash="unused",
                profile=Profile(nickname=f"봄한글날{i}"),
                created_at=WHEN,
                status="withdrawn" if i == 102 else "active",
            )
            for i in range(1, 103)
        )
        db.commit()
    candidates["user"] = range(1, 105)
    body = search(api, q="한글")
    assert len(body["sections"]["users"]) == 5
    assert body["counts"]["users"] == 100 and body["counts_capped"] == ["users"]
    assert {"match_phrase": {"nickname": "한글"}} in requests[0]["bool"]["should"]
    first = search(api, q="MEMBER", scope="users", limit=2)
    second = search(api, q="MEMBER", scope="users", limit=2, cursor=first["next_cursor"])
    assert {"prefix": {"handle": "member"}} in requests[-1]["bool"]["should"]
    assert second["counts"]["users"] is None
    assert [u["handle"] for u in first["items"] + second["items"]] == [
        "member101",
        "member100",
        "member99",
        "member98",
    ]
    assert search(api, q="없는말", scope="users")["items"] == []


def test_current_blocks_review_and_visible_post_counts(
    directory_api, auth_client, other_client, engine
):
    api, candidates, requests = directory_api
    create(auth_client, tags=["커피", "커피차", "커피집"])
    extra = create(auth_client, tags=["커피차"])
    create(other_client, tags=["커피"])
    candidates.update(user=[1, 2], tag=[1, 2, 3])
    with Session(engine) as db:
        db.execute(update(Hashtag).where(Hashtag.name == "커피집").values(review_status="rejected"))
        db.commit()
    assert search(api, q="#커피", scope="tags", limit=1)["items"] == [
        {"name": "커피", "post_count": 2}
    ]
    assert requests[-1] == {"prefix": {"tag": "커피"}}
    assert other_client.put("/api/users/tester1/block").is_success
    api.cookies.update(auth_client.cookies)
    assert [u["handle"] for u in search(api, q="tester")["sections"]["users"]] == ["tester1"]
    assert search(api, q="커피")["sections"]["tags"] == [
        {"name": "커피차", "post_count": 2},
        {"name": "커피", "post_count": 1},
    ]
    with Session(engine) as db:
        db.execute(update(Post).where(Post.id == extra).values(status="hidden"))
        db.commit()
    body = search(api, q="커피", scope="tags", limit=1)
    assert body["items"] == [{"name": "커피", "post_count": 1}]
    assert body["counts"]["tags"] == 2 and body["next_cursor"] is None


def test_sql_for_single_character_disabled_and_excess_candidates(
    directory_api, auth_client, monkeypatch
):
    api, candidates, requests = directory_api
    assert search(api, q="닉", scope="users")["counts"]["users"] == 1
    monkeypatch.setattr(settings, "search_directory_enabled", False)
    assert search(api, q="닉네", scope="users")["counts"]["users"] == 1
    assert requests == []
    monkeypatch.setattr(settings, "search_directory_enabled", True)
    candidates["user"] = range(2, 503)
    assert search(api, q="닉네", scope="users")["counts"]["users"] == 1
    assert len(requests) == 1


@pytest.mark.parametrize(
    "body",
    [
        result() | {"timed_out": True},
        result() | {"_shards": {"failed": 1}},
        result() | {"terminated_early": True},
        result() | {"hits": {"total": {"value": 501, "relation": "gte"}, "hits": []}},
        result("user:1", "user:1"),
        result("tag:1"),
        result("user:0"),
        {},
    ],
)
def test_partial_or_invalid_results_restore_sql(body, monkeypatch):
    monkeypatch.setattr(settings, "search_directory_enabled", True)
    transport = httpx2.MockTransport(lambda _: httpx2.Response(200, json=body))
    with httpx2.Client(base_url="http://es/posts/", transport=transport) as es:
        assert directory.candidates(es, "user", "이름") is None
