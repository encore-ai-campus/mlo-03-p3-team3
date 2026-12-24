"""사람 태그(@아이디) 알림 (#196)."""

import pytest

from tests.helpers import set_user, signed_up
from tests.posts.test_reactions import create
from tmi_sns.modules.notifications.mentions import MENTION_LIMIT, find_handles


def alerts(client) -> list[tuple[str, int]]:
    items = client.get("/api/me/notifications").json()["items"]
    return [(item["type"], item["target_id"]) for item in items]


def write_comment(client, post_id: int, content: str) -> dict:
    response = client.post(f"/api/posts/{post_id}/comments", json={"content": content})
    assert response.status_code == 201, response.text
    return response.json()


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("@tester2 안녕", ["tester2"]),
        ("안녕@tester2님, (@tester3)", ["tester2", "tester3"]),
        ("@tester3 @tester2 @tester3", ["tester3", "tester2"]),
        ("@Tester2", ["tester2"]),
        ("mail@tester2.com https://example.com/@tester2", []),
        ("@ab @abcdefghijklmnopqrstu @@tester2 @", []),
    ],
)
def test_find_handles(text, expected):
    assert find_handles(text) == expected


def test_post_mention_notifies_and_links_to_post(auth_client, other_client):
    post_id = create(auth_client, content="@tester2 같이 가요 @tester2 @nobody_here")["id"]

    [item] = other_client.get("/api/me/notifications").json()["items"]
    assert (item["type"], item["target_type"], item["target_id"]) == ("mention", "post", post_id)
    assert item["actor"]["handle"] == "tester1" and item["group_count"] == 1


def test_editing_notifies_only_newly_added_people(new_client, auth_client, other_client):
    third = signed_up(new_client(), "tester3")
    post_id = create(auth_client, content="@tester2")["id"]

    def edit(content: str) -> None:
        response = auth_client.patch(f"/api/posts/{post_id}", json={"content": content})
        assert response.status_code == 200, response.text

    other_client.post("/api/me/notifications/read", json={"all": True})
    edit("@tester2 @tester3")
    # 뺐다가 다시 넣어도 이미 알린 사람에게는 또 알리지 않는다.
    edit("모두 뺌")
    edit("@tester2 @tester3")

    page = other_client.get("/api/me/notifications").json()
    assert len(page["items"]) == 1 and page["unread_count"] == 0
    [item] = third.get("/api/me/notifications").json()["items"]
    assert item["type"] == "mention" and item["group_count"] == 1


def test_editing_other_fields_does_not_notify_old_mentions(auth_client, other_client):
    other_client.put("/api/me/notification-settings", json={"mention": False})
    post_id = create(auth_client, content="@tester2")["id"]
    other_client.put("/api/me/notification-settings", json={"mention": True})

    auth_client.patch(f"/api/posts/{post_id}", json={"title": "제목만"})
    auth_client.patch(f"/api/posts/{post_id}", json={"content": "@tester2 오타 수정"})
    assert alerts(other_client) == []


def test_comment_mention_on_create_and_edit(new_client, auth_client, other_client):
    third = signed_up(new_client(), "tester3")
    post_id = create(auth_client)["id"]

    comment = write_comment(other_client, post_id, "@tester3 이거 봐")
    assert alerts(third) == [("mention", post_id)]
    assert alerts(auth_client) == [("comment", post_id)]

    auth_client.post("/api/me/notifications/read", json={"all": True})
    other_client.patch(f"/api/comments/{comment['id']}", json={"content": "@tester3 @tester1"})
    assert alerts(third) == [("mention", post_id)]
    assert alerts(auth_client) == [("mention", post_id), ("comment", post_id)]


def test_mentioned_post_author_gets_one_alert(auth_client, other_client):
    post_id = create(auth_client)["id"]
    write_comment(other_client, post_id, "@tester1 좋은 글이에요")
    assert alerts(auth_client) == [("mention", post_id)]

    # 언급 알림을 껐으면 원래의 댓글 알림은 그대로 받는다.
    auth_client.put("/api/me/notification-settings", json={"mention": False})
    write_comment(other_client, post_id, "@tester1 또 왔어요")
    assert alerts(auth_client) == [("comment", post_id), ("mention", post_id)]


def test_self_withdrawn_and_blocked_are_not_notified(engine, new_client, auth_client, other_client):
    gone = signed_up(new_client(), "tester3")
    set_user(engine, "tester3", status="withdrawn")
    other_client.put("/api/users/tester1/block")

    create(auth_client, content="@tester1 @tester2 @tester3")
    set_user(engine, "tester3", status="active")
    other_client.delete("/api/users/tester1/block")
    assert alerts(auth_client) == alerts(other_client) == alerts(gone) == []


def test_person_who_cannot_see_the_post_is_not_notified(new_client, auth_client, other_client):
    """글 작성자와 차단 관계면 글을 열 수 없으므로, 제3자의 댓글에서 태그돼도 알리지 않는다."""
    third = signed_up(new_client(), "tester3")
    post_id = create(auth_client)["id"]
    third.put("/api/users/tester1/block")

    write_comment(other_client, post_id, "@tester3 봐 봐")
    third.delete("/api/users/tester1/block")
    assert alerts(third) == []


def test_only_first_ten_people_are_notified(new_client, auth_client):
    people = [signed_up(new_client(), f"person{n:02}") for n in range(MENTION_LIMIT + 1)]
    create(auth_client, content=" ".join(f"@person{n:02}" for n in range(MENTION_LIMIT + 1)))
    assert [len(alerts(person)) for person in people] == [1] * MENTION_LIMIT + [0]
