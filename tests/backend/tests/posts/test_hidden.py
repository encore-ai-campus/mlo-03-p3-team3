"""관심 없음(REC-F3). 누른 글은 그 회원의 추천에서만 빠진다."""

from uuid import uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from tests.contracts import problems
from tmi_sns.common import event_log
from tmi_sns.modules.posts.models import HiddenPost


@pytest.fixture
def post_id(other_client) -> int:
    response = other_client.post("/api/posts", json={"title": "제목", "content": "본문"})
    assert response.status_code == 201, response.text
    return response.json()["id"]


@pytest.fixture
def sent(monkeypatch) -> list[dict]:
    events = []

    def publish(message, key=None):
        assert problems(message) == [] and key == message["payload"]["user_id"]
        events.append(message)
        return True

    monkeypatch.setattr(event_log, "publish", publish)
    return events


def names(sent) -> list[str]:
    return [m["event_type"] for m in sent if m["event_type"].startswith("post.")]


def recommended(client, **params) -> dict:
    return client.get("/api/feed", params={"tab": "recommended", **params}).json()


def shown(client) -> set[int]:
    return {item["id"] for item in recommended(client)["items"]}


def test_hidden_post_leaves_only_my_recommendations(auth_client, client, post_id, sent):
    assert post_id in shown(auth_client)
    assert auth_client.put(f"/api/posts/{post_id}/hide").status_code == 204

    assert post_id not in shown(auth_client)
    assert post_id in shown(client)
    latest = auth_client.get("/api/feed", params={"tab": "latest"}).json()["items"]
    assert post_id in {item["id"] for item in latest}
    assert auth_client.get(f"/api/posts/{post_id}").status_code == 200

    assert auth_client.delete(f"/api/posts/{post_id}/hide").status_code == 204
    assert post_id in shown(auth_client)


def test_post_hidden_after_the_list_was_made_is_not_on_the_next_page(
    auth_client, other_client, sent
):
    made = [
        other_client.post("/api/posts", json={"title": f"글 {n}", "content": "본문"}).json()["id"]
        for n in range(3)
    ]
    first = recommended(auth_client, limit=1)
    [left, _] = set(made) - {first["items"][0]["id"]}
    auth_client.put(f"/api/posts/{left}/hide")

    page = recommended(auth_client, limit=5, cursor=first["next_cursor"])
    assert left not in {item["id"] for item in page["items"]}
    served = [m["payload"] for m in sent if m["event_type"] == "feed.served"][-1]
    assert served["post_ids"] == [item["id"] for item in page["items"]]


def test_pressing_twice_is_recorded_once(auth_client, post_id, engine, sent):
    seen = str(uuid4())
    for _ in range(2):
        body = {"impression_id": seen}
        assert auth_client.put(f"/api/posts/{post_id}/hide", json=body).status_code == 204
    for _ in range(2):
        assert auth_client.delete(f"/api/posts/{post_id}/hide").status_code == 204

    assert names(sent) == ["post.not_interested", "post.interest_restored"]
    pressed, undone = (m["payload"] for m in sent if m["event_type"].startswith("post."))
    assert pressed["impression_id"] == seen and pressed["post_id"] == post_id
    assert "impression_id" not in undone
    with Session(engine) as db:
        assert db.scalar(select(func.count()).select_from(HiddenPost)) == 0


def test_needs_login_and_a_visible_post(client, auth_client, post_id, sent):
    assert client.put(f"/api/posts/{post_id}/hide").status_code == 401
    assert auth_client.put("/api/posts/999999/hide").status_code == 404
    assert names(sent) == []
