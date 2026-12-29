"""검색 최초 요청, 필터, 이어 받기, 클릭을 같은 검색으로 연결한다 (#408)."""

import json
import uuid
from types import SimpleNamespace

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from tests.events.test_collect import batch, one
from tests.search.test_search import create, search_events
from tmi_sns.common.outbox import ACTIVITY_ENVELOPE
from tmi_sns.core.config import settings
from tmi_sns.modules.events.models import EventOutbox
from tmi_sns.modules.posts.models import Hashtag
from tmi_sns.modules.search import service, tracking

VISIT = str(uuid.uuid4())


@pytest.fixture(autouse=True)
def signing(monkeypatch):
    monkeypatch.setattr(settings, "impression_signing_key", "s" * 32)


def find(client, previous=None, *, q="비공개단어", visit=VISIT, **params):
    headers = {"X-Search-Visit": visit}
    if previous:
        headers["X-Search-Context"] = previous["tracking"]["context"]
    response = client.get("/api/search", params={"q": q, **params}, headers=headers)
    assert response.status_code == 200
    return response.json()


def clicked(token, **extra):
    return one({"result_token": token, **extra}, "search.result_clicked")


def send(client, *events, visit=VISIT):
    response = client.post("/api/events", json=batch(*events, session_id=visit))
    assert response.status_code == 202
    return response.json()


def test_search_to_click(auth_client, caplog):
    for n in range(3):
        create(auth_client, title=f"비공개단어 {n}")
    first = find(auth_client)
    posts = find(auth_client, first, scope="posts")
    popular = find(auth_client, posts, scope="posts", sort="popular", limit=1)
    page = find(
        auth_client, popular, scope="posts", sort="popular", limit=1, cursor=popular["next_cursor"]
    )
    assert all(r["search_id"] == first["search_id"] for r in (posts, popular, page))
    token = page["tracking"]["posts"][0]
    assert send(auth_client, clicked(token)) == {"accepted": 1, "rejected": 0}
    sent = search_events(caplog)
    served = [e["payload"] for e in sent if e["event_type"] == "search.served"]
    assert served == [
        {
            "user_id": None,
            "search_id": first["search_id"],
            "scope": reply["scope"],
            "sort": order,
            "rank_basis": "search",
            "first_position": rank,
            "post_ids": [item["id"] for item in items],
        }
        for reply, order, rank, items in (
            (first, "latest", 1, first["sections"]["posts"]),
            (posts, "latest", 1, posts["items"]),
            (popular, "popular", 1, popular["items"]),
            (page, "popular", 2, page["items"]),
        )
    ]
    assert all(r["tracking"]["context"] not in caplog.text for r in (first, posts, popular, page))
    assert popular["next_cursor"] not in caplog.text
    events = [e for e in sent if e["event_type"] != "search.served"]
    assert [e["event_type"] for e in events] == [
        "search.completed",
        "search.refined",
        "search.refined",
        "search.result_clicked",
    ]
    assert {e["payload"]["search_id"] for e in events} == {first["search_id"]}
    assert [e["payload"]["change"] for e in events[1:3]] == ["scope", "sort"]
    assert events[-1]["payload"] == {
        "search_id": first["search_id"],
        "scope": "posts",
        "sort": "popular",
        "object_type": "post",
        "object_id": page["items"][0]["id"],
        "rank": 2,
        "user_id": events[0]["payload"]["user_id"],
    }
    assert token not in caplog.text and "비공개단어" not in caplog.text


def test_guest_and_all_sections(auth_client, client, engine, caplog):
    post = create(auth_client, title="tester1", tags=["tester1"])
    page = find(client, q="tester1")
    proofs = page["tracking"]
    assert send(client, *(clicked(proofs[k][0]) for k in ("posts", "users", "tags"))) == {
        "accepted": 3,
        "rejected": 0,
    }
    events = search_events(caplog)
    assert events[1]["event_type"] == "search.served"
    assert events[1]["payload"]["post_ids"] == [post]
    rows = [e["payload"] for e in events[2:]]
    with Session(engine) as db:
        tag_id = db.scalar(select(Hashtag.id).where(Hashtag.name == "tester1"))
    assert [r["object_type"] for r in rows] == ["post", "user", "tag"]
    assert rows[0]["object_id"] == post and rows[2]["object_id"] == tag_id
    assert all(r["user_id"] is None and r["rank"] == 1 for r in rows)
    assert "tester1" not in json.dumps(rows)


def test_wrong_context_and_forged_click(auth_client, other_client, caplog):
    create(auth_client, title="비공개단어")
    first = find(auth_client)
    token = first["tracking"]["posts"][0]
    for bad in (find(other_client, first), find(auth_client, first, q="다른말")):
        assert bad["tracking"] is None and bad["search_id"] != first["search_id"]
    assert send(other_client, clicked(token))["rejected"] == 1
    assert send(auth_client, clicked(token), visit=str(uuid.uuid4()))["rejected"] == 1
    assert send(
        auth_client,
        clicked(token + "x"),
        clicked(token, user_id=1),
        clicked(token, rank=1),
        clicked(first["tracking"]["context"]),
        clicked(token),
    ) == {"accepted": 1, "rejected": 4}
    assert (
        len([e for e in search_events(caplog) if e["event_type"] == "search.result_clicked"]) == 1
    )


def test_zero_results_suggestions_and_no_key(client, caplog, monkeypatch):
    first = find(client)
    assert not first["tracking"]["posts"] and first["suggestions"] is not None
    assert find(client, scope="users", suggest=True)["tracking"] is None
    assert find(client, first)["search_id"] == first["search_id"]
    monkeypatch.setattr(settings, "impression_signing_key", "")
    assert find(client)["tracking"] is None
    assert find(client, first, scope="users")["tracking"] is None
    events = search_events(caplog)
    assert [e["event_type"] for e in events] == [
        "search.completed",
        "search.served",
        "search.served",
        "search.completed",
        "search.served",
        "search.served",
    ]
    assert events[1]["payload"] == events[2]["payload"]
    assert events[-1]["payload"]["rank_basis"] == "page"
    assert events[-1]["payload"]["search_id"] != first["search_id"]
    assert all(e["payload"]["post_ids"] == [] for e in events if e["event_type"] == "search.served")


def test_outbox_retry_is_idempotent(auth_client, engine, monkeypatch):
    monkeypatch.setattr(settings, "activity_outbox_enabled", True)
    first = find(auth_client, q="tester")
    users = find(auth_client, first, q="tester", scope="users")
    click = clicked(users["tracking"]["users"][0])
    for _ in range(2):
        assert send(auth_client, click)["accepted"] == 1
    with Session(engine) as db:
        rows = db.scalars(select(EventOutbox).where(EventOutbox.event_type.like("search.%"))).all()
        assert sorted(row.event_type for row in rows) == [
            "search.completed",
            "search.refined",
            "search.result_clicked",
            "search.served",
            "search.served",
        ]
        assert all(
            row.payload[ACTIVITY_ENVELOPE]["payload"]["search_id"] == first["search_id"]
            for row in rows
        )


def test_expiry_and_cursor_binding(auth_client, caplog, monkeypatch):
    for n in range(3):
        create(auth_client, title=f"비공개단어 {n}")
    first = find(auth_client, scope="posts", limit=1)
    other = find(auth_client, scope="posts", limit=2)
    assert first["search_id"] != other["search_id"]
    wrong = find(auth_client, first, scope="posts", cursor=other["next_cursor"])
    assert wrong["items"] and wrong["tracking"] is None
    changed = find(auth_client, first, scope="users")
    assert changed["search_id"] == first["search_id"]
    token = first["tracking"]["posts"][0]
    expiry = int(first["tracking"]["context"].split(".")[1])
    monkeypatch.setattr(tracking, "time", SimpleNamespace(time=lambda: expiry + 1))
    assert find(auth_client, first, scope="tags")["tracking"] is None
    assert send(auth_client, clicked(token))["accepted"] == 1
    monkeypatch.setattr(tracking, "time", SimpleNamespace(time=lambda: expiry + 121))
    assert send(auth_client, clicked(token))["rejected"] == 1
    assert [e["event_type"] for e in search_events(caplog)] == [
        "search.completed",
        "search.served",
        "search.completed",
        "search.served",
        "search.served",
        "search.refined",
        "search.served",
        "search.served",
        "search.result_clicked",
    ]
    events = search_events(caplog)
    assert events[4]["payload"]["search_id"] == wrong["search_id"] != first["search_id"]
    assert events[4]["payload"]["rank_basis"] == events[7]["payload"]["rank_basis"] == "page"
    assert events[6]["payload"]["post_ids"] == []


def test_unavailable_tracking_does_not_block_search(client, caplog):
    assert find(client, visit="invalid")["tracking"] is None
    for context in ("-", "invalid"):
        response = client.get(
            "/api/search", params={"q": "가"}, headers={"X-Search-Context": context}
        )
        assert response.status_code == 200
        assert response.json()["tracking"] is None
    events = search_events(caplog)
    assert [e["event_type"] for e in events] == ["search.completed"] + ["search.served"] * 3
    assert [e["payload"]["rank_basis"] for e in events[1:]] == ["search", "page", "page"]


def test_retry_keeps_the_returned_page_key_and_rank(auth_client, caplog):
    for n in range(4):
        create(auth_client, title=f"비공개단어 {n}")
    first = find(auth_client, scope="posts", limit=2)
    for _ in range(2):
        page = find(auth_client, first, scope="posts", cursor=first["next_cursor"], limit=1)
    events = search_events(caplog)
    assert [e["event_type"] for e in events] == ["search.completed"] + ["search.served"] * 3
    assert events[-1]["event_id"] != events[-2]["event_id"]
    assert events[-1]["payload"] == events[-2]["payload"]
    assert events[-1]["payload"]["first_position"] == 3
    assert events[-1]["payload"]["post_ids"] == [page["items"][0]["id"]]


@pytest.mark.parametrize("cdc", [False, True])
def test_served_failure_is_isolated(auth_client, engine, monkeypatch, caplog, cdc):
    for n in range(2):
        create(auth_client, title=f"비공개단어 {n}")
    monkeypatch.setattr(settings, "activity_outbox_enabled", cdc)
    original = service.log_event

    def fail_page(kind, *args, **kwargs):
        if kind == "search.served":
            raise RuntimeError("비공개단어")
        return original(kind, *args, **kwargs)

    monkeypatch.setattr(service, "log_event", fail_page)
    first = find(auth_client, scope="posts", limit=1)
    second = find(auth_client, first, scope="posts", cursor=first["next_cursor"])
    assert first["items"] and second["items"]
    assert caplog.text.count("search served failed: RuntimeError") == 2
    assert "비공개단어" not in caplog.text
    if cdc:
        with Session(engine) as db:
            assert db.scalars(
                select(EventOutbox.event_type).where(EventOutbox.event_type.like("search.%"))
            ).all() == ["search.completed"]
    else:
        assert [e["event_type"] for e in search_events(caplog)] == ["search.completed"]
