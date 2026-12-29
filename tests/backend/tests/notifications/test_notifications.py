from tests.helpers import signed_up
from tests.posts.test_reactions import create


def items(client) -> list[dict]:
    return client.get("/api/me/notifications").json()["items"]


def test_like_comment_follow_create_notifications(auth_client, other_client):
    post_id = create(auth_client)["id"]

    other_client.put(f"/api/posts/{post_id}/like")
    other_client.post(f"/api/posts/{post_id}/comments", json={"content": "좋아요"})
    other_client.put("/api/users/tester1/follow")

    page = auth_client.get("/api/me/notifications").json()
    assert [item["type"] for item in page["items"]] == ["follow", "comment", "like"]
    assert page["unread_count"] == 3
    like = page["items"][2]
    assert like["actor"]["handle"] == "tester2"
    assert (like["target_type"], like["target_id"], like["read"]) == ("post", post_id, False)
    # 행동한 쪽은 알림을 받지 않는다.
    assert items(other_client) == []


def test_own_actions_do_not_notify(auth_client):
    post_id = create(auth_client)["id"]
    auth_client.put(f"/api/posts/{post_id}/like")
    auth_client.post(f"/api/posts/{post_id}/comments", json={"content": "셀프"})
    assert items(auth_client) == []


def test_same_target_is_grouped(new_client, auth_client, other_client):
    post_id = create(auth_client)["id"]
    third = signed_up(new_client(), "tester3")

    other_client.put(f"/api/posts/{post_id}/like")
    third.put(f"/api/posts/{post_id}/like")
    [notification] = items(auth_client)
    assert notification["group_count"] == 2
    assert notification["actor"]["handle"] == "tester3"

    # 읽은 뒤 새 행동이 오면 다시 1부터 센다.
    auth_client.post("/api/me/notifications/read", json={"all": True})
    other_client.delete(f"/api/posts/{post_id}/like")
    other_client.put(f"/api/posts/{post_id}/like")
    [notification] = items(auth_client)
    assert (notification["group_count"], notification["read"]) == (1, False)


def test_mark_read_by_ids_and_all(auth_client, other_client):
    first = create(auth_client)["id"]
    second = create(auth_client)["id"]
    other_client.put(f"/api/posts/{first}/like")
    other_client.put(f"/api/posts/{second}/like")
    newest, oldest = items(auth_client)

    assert (
        auth_client.post("/api/me/notifications/read", json={"ids": [oldest["id"]]}).status_code
        == 204
    )
    page = auth_client.get("/api/me/notifications").json()
    assert page["unread_count"] == 1
    assert [item["read"] for item in page["items"]] == [False, True]

    auth_client.post("/api/me/notifications/read", json={"all": True})
    assert auth_client.get("/api/me/notifications").json()["unread_count"] == 0
    # 남의 알림 id는 바꾸지 못한다.
    other_client.post("/api/me/notifications/read", json={"ids": [newest["id"]]})


def test_mark_read_requires_exactly_one_option(auth_client):
    for body in ({}, {"all": True, "ids": [1]}, {"all": False}):
        assert auth_client.post("/api/me/notifications/read", json=body).status_code == 422


def test_settings_default_on_and_disable_type(auth_client, other_client):
    assert auth_client.get("/api/me/notification-settings").json() == {
        "comment": True,
        "mention": True,
        "like": True,
        "follow": True,
        "invite": True,
    }
    response = auth_client.put("/api/me/notification-settings", json={"like": False})
    assert response.status_code == 200
    assert response.json()["like"] is False and response.json()["comment"] is True

    post_id = create(auth_client)["id"]
    other_client.put(f"/api/posts/{post_id}/like")
    other_client.post(f"/api/posts/{post_id}/comments", json={"content": "댓글"})
    assert [item["type"] for item in items(auth_client)] == ["comment"]
    assert auth_client.put("/api/me/notification-settings", json={"ads": True}).status_code == 422


def test_blocked_actor_is_hidden_and_not_notified(auth_client, other_client):
    post_id = create(auth_client)["id"]
    other_client.put(f"/api/posts/{post_id}/like")
    auth_client.put("/api/users/tester2/block")

    page = auth_client.get("/api/me/notifications").json()
    assert page["items"] == [] and page["unread_count"] == 0


def test_notifications_paginate(new_client, auth_client):
    for n in range(3):
        signed_up(new_client(), f"fan{n}user").put("/api/users/tester1/follow")
    page = auth_client.get("/api/me/notifications?limit=2").json()
    assert len(page["items"]) == 2 and page["next_cursor"]
    rest = auth_client.get(f"/api/me/notifications?limit=2&cursor={page['next_cursor']}").json()
    assert len(rest["items"]) == 1 and rest["next_cursor"] is None
