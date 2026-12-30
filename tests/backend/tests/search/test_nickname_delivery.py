"""#412·#413 프로필 변경부터 발행·재처리와 전체·회원 탭 응답까지."""

import json

import httpx2
import pytest
from fastapi.testclient import TestClient

from tests.events.test_publisher import FakeKafka, send
from tests.search.test_directory import result
from tests.search.test_directory_index import index
from tests.search.test_elasticsearch import hits
from tests.search.test_search import search
from tmi_sns.core.config import settings
from tmi_sns.db import elasticsearch
from tmi_sns.main import app


def test_nickname_delivery_and_replay(engine, auth_client, monkeypatch):
    # 외부 Kafka와 ES만 대체한다. 늦은 이벤트의 버전 충돌과 일시 실패를 재현한다.
    kafka = FakeKafka()
    version = 0
    source = {}
    available = True

    def respond(request):
        nonlocal version, source
        if request.url.path == "/posts/_search":
            return hits()
        if request.url.path == "/tmi-directory/_search":
            kind, query = json.loads(request.content)["query"]["bool"]["filter"]
            ids = []
            if kind["term"]["kind"] == source.get("kind") == "user":
                term = query["bool"]["should"][1]["match_phrase"]["nickname"]
                if term in source["nickname"]:
                    ids.append("user:1")
            return httpx2.Response(200, json=result(*ids))
        assert request.url.path == "/tmi-directory-v1/_bulk"
        if not available:
            return httpx2.Response(503)
        action, document = map(json.loads, request.content.splitlines())
        meta = action["index"]
        assert meta["_id"] == "user:1" and meta["version_type"] == "external"
        response = {"_id": meta["_id"]}
        if meta["version"] > version:
            version, source = meta["version"], document
            response["status"] = 200
        else:
            response.update(status=409, error={"type": "version_conflict_engine_exception"})
        return httpx2.Response(200, json={"items": [{"index": response}]})

    def publish():
        send(engine, kafka)
        [msg] = kafka.received
        kafka.received.clear()
        assert (msg["topic"], msg["key"]) == (index.OPS, "1")
        return json.loads(msg["value"])

    def change(name):
        assert auth_client.patch("/api/me/profile", json={"nickname": name}).is_success
        event = publish()
        assert event["event_type"] == "account.nickname_changed"
        return event

    def visible(name, expected):
        for scope in ("all", "users"):
            body = search(api, q=name, scope=scope)
            users = body["sections"]["users"] if scope == "all" else body["items"]
            assert [u["handle"] for u in users] == (["tester1"] if expected else [])

    posts = httpx2.Client(base_url="http://es/posts/", transport=httpx2.MockTransport(respond))
    monkeypatch.setattr(settings, "search_backend", "elasticsearch")
    monkeypatch.setattr(settings, "search_directory_enabled", True)
    monkeypatch.setattr(settings, "account_nickname_outbox_enabled", True)
    monkeypatch.setattr(elasticsearch, "connect", lambda index, timeout: posts)
    with (
        TestClient(app) as api,
        httpx2.Client(
            base_url="http://es/tmi-directory-v1/", transport=httpx2.MockTransport(respond)
        ) as es,
    ):
        created = publish()
        first = change("조각달")
        index.apply_event(es, engine, index.OPS, first)
        visible("조각달", True)
        middle = change("여름바다")
        last = change("아침햇살")
        available = False
        with pytest.raises(httpx2.HTTPStatusError):
            index.apply_event(es, engine, index.OPS, last)
        visible("아침햇살", False)
        available = True
        for event in (last, last, middle, first, created):
            index.apply_event(es, engine, index.OPS, event)
        assert source["nickname"] == "아침햇살"
        visible("아침햇살", True)
        visible("조각달", False)
        visible("여름바다", False)
        assert auth_client.delete("/api/me").is_success
        for event in (publish(), last, first, created):
            index.apply_event(es, engine, index.OPS, event)
        assert source == {"kind": "withdrawn"}
        visible("아침햇살", False)
