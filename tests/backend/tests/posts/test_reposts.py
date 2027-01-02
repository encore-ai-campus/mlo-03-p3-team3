from uuid import uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from tests.helpers import signed_up
from tests.notifications.test_notifications import items
from tests.posts.test_events import logged
from tests.posts.test_reactions import create, set_post
from tmi_sns.modules.posts.models import Repost


def count(engine) -> int:
    with Session(engine) as session:
        return session.scalar(select(func.count()).select_from(Repost))


def test_repost_and_undo(auth_client, other_client, engine):
    post_id, seen = create(other_client)["id"], str(uuid4())
    url = f"/api/posts/{post_id}"
    for _ in range(2):
        answer = auth_client.put(f"{url}/repost", json={"impression_id": seen})
        assert answer.status_code == 204
    assert count(engine) == 1

    def shown(client) -> list[bool]:
        listed = client.get("/api/posts").json()["items"]
        found = [item["reposted_by_me"] for item in listed if item["id"] == post_id]
        return [client.get(url).json()["reposted_by_me"], *found]

    assert shown(auth_client) == [True, True]
    assert shown(other_client) == [False, False]

    for _ in range(2):
        assert auth_client.delete(f"{url}/repost").status_code == 204
    assert count(engine) == 0 and shown(auth_client) == [False, False]

    added, removed = logged(engine, "repost.")  # 실제로 바뀐 때만 남는다
    assert [added.event_type, removed.event_type] == ["repost.added", "repost.removed"]
    assert added.payload == removed.payload | {"impression_id": seen}
    assert removed.payload == {"user_id": removed.payload["user_id"], "post_id": post_id}


def test_reposted_by_me_is_false_for_guests(client, auth_client, other_client):
    post_id = create(other_client)["id"]
    auth_client.put(f"/api/posts/{post_id}/repost")
    assert client.get(f"/api/posts/{post_id}").json()["reposted_by_me"] is False


@pytest.mark.parametrize("state", ["mine", "hidden", "deleted", "blocked", "missing"])
def test_posts_that_cannot_be_reposted(auth_client, other_client, engine, state):
    post_id = create(auth_client if state == "mine" else other_client)["id"]
    if state == "hidden":
        set_post(engine, post_id, status="hidden")
    elif state == "deleted":
        other_client.delete(f"/api/posts/{post_id}")
    elif state == "blocked":
        auth_client.put("/api/users/tester2/block")
    elif state == "missing":
        post_id = 999
    expected = 409 if state == "mine" else 404
    assert auth_client.put(f"/api/posts/{post_id}/repost").status_code == expected
    assert count(engine) == 0


def test_undo_works_after_the_post_is_gone(auth_client, other_client, engine):
    post_id = create(other_client)["id"]
    auth_client.put(f"/api/posts/{post_id}/repost")
    other_client.delete(f"/api/posts/{post_id}")
    assert auth_client.delete(f"/api/posts/{post_id}/repost").status_code == 204
    assert count(engine) == 0


def test_repost_requires_login(client):
    assert client.put("/api/posts/1/repost").status_code == 401
    assert client.delete("/api/posts/1/repost").status_code == 401


def test_reposts_of_a_post_are_one_notification(auth_client, other_client, new_client):
    post_id = create(auth_client)["id"]
    for api in (other_client, signed_up(new_client(), "tester3")):
        assert api.put(f"/api/posts/{post_id}/repost").status_code == 204
    [item] = items(auth_client)
    assert (item["type"], item["target_id"], item["group_count"]) == ("repost", post_id, 2)
    assert item["actor"]["handle"] == "tester3"


def test_repost_notification_follows_the_like_setting(auth_client, other_client):
    post_id = create(auth_client)["id"]
    auth_client.put("/api/me/notification-settings", json={"like": False})
    other_client.put(f"/api/posts/{post_id}/repost")
    assert items(auth_client) == []
