"""댓글 답글 (#194). 답글은 항상 원댓글을 가리키고 한 단계만 들여쓴다."""

import pytest
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from tests.helpers import signed_up
from tmi_sns.modules.events.models import EventOutbox
from tmi_sns.modules.posts.models import Comment


@pytest.fixture
def post_id(auth_client) -> int:
    response = auth_client.post("/api/posts", json={"title": "제목", "content": "본문"})
    return response.json()["id"]


@pytest.fixture
def third(new_client):
    return signed_up(new_client(), "tester3")


def write(client, post_id: int, content="댓글", reply_to=None, expected=201) -> dict:
    body = {"content": content}
    if reply_to is not None:
        body["reply_to_id"] = reply_to
    response = client.post(f"/api/posts/{post_id}/comments", json=body)
    assert response.status_code == expected, response.text
    return response.json()


def roots(client, post_id: int) -> list[dict]:
    return client.get(f"/api/posts/{post_id}/comments").json()["items"]


def replies(client, comment_id: int, **params) -> dict:
    response = client.get(f"/api/comments/{comment_id}/replies", params=params)
    assert response.status_code == 200, response.text
    return response.json()


def ids(items: list[dict]) -> list[int]:
    return [item["id"] for item in items]


def alerts(client) -> list[tuple[str, str]]:
    items = client.get("/api/me/notifications").json()["items"]
    return sorted((item["type"], item["actor"]["handle"]) for item in items)


def set_status(engine, comment_id: int, status: str) -> None:
    with Session(engine) as session:
        session.execute(update(Comment).where(Comment.id == comment_id).values(status=status))
        session.commit()


def test_reply_to_reply_stays_under_the_same_root(auth_client, other_client, client, post_id):
    root = write(auth_client, post_id)
    first = write(other_client, post_id, "@tester1 답글", root["id"])
    second = write(auth_client, post_id, "@tester2 답글", first["id"])

    assert root["parent_id"] is None and root["reply_count"] == 0
    assert first["parent_id"] == second["parent_id"] == root["id"]
    [listed] = roots(client, post_id)
    assert listed["id"] == root["id"] and listed["reply_count"] == 2
    assert ids(replies(client, root["id"])["items"]) == [first["id"], second["id"]]
    assert client.get(f"/api/posts/{post_id}").json()["comment_count"] == 3


def test_replies_are_paged_oldest_first(auth_client, client, post_id):
    root = write(auth_client, post_id)
    made = [write(auth_client, post_id, f"답글 {i}", root["id"])["id"] for i in range(3)]

    first = replies(client, root["id"], limit=2)
    second = replies(client, root["id"], limit=2, cursor=first["next_cursor"])
    assert ids(first["items"] + second["items"]) == made and second["next_cursor"] is None


def test_rejects_unknown_or_other_posts_comment(auth_client, client, post_id):
    other_post = auth_client.post("/api/posts", json={"title": "다른 글", "content": "본문"}).json()
    elsewhere = write(auth_client, other_post["id"])
    reply = write(auth_client, other_post["id"], reply_to=elsewhere["id"])

    write(auth_client, post_id, reply_to=elsewhere["id"], expected=404)
    write(auth_client, post_id, reply_to=99999, expected=404)
    write(auth_client, post_id, reply_to=0, expected=422)
    assert client.get("/api/comments/99999/replies").status_code == 404
    assert client.get(f"/api/comments/{reply['id']}/replies").status_code == 404


@pytest.mark.parametrize("status", ["deleted", "hidden"])
def test_cannot_reply_under_deleted_or_hidden_root(auth_client, client, engine, post_id, status):
    root = write(auth_client, post_id)
    reply = write(auth_client, post_id, "남는 답글", root["id"])
    set_status(engine, root["id"], status)

    write(auth_client, post_id, reply_to=root["id"], expected=409)
    write(auth_client, post_id, reply_to=reply["id"], expected=409)
    [listed] = roots(client, post_id)
    assert listed["content"] is None and listed["reply_count"] == 1
    assert ids(replies(client, root["id"])["items"]) == [reply["id"]]


def test_deleting_root_keeps_replies_and_counts(auth_client, client, post_id):
    root = write(auth_client, post_id)
    write(auth_client, post_id, "답글", root["id"])
    assert auth_client.delete(f"/api/comments/{root['id']}").status_code == 204

    assert client.get(f"/api/posts/{post_id}").json()["comment_count"] == 1
    assert roots(client, post_id)[0]["reply_count"] == 1


def test_deleted_reply_disappears_and_hidden_reply_keeps_place(
    auth_client, client, engine, post_id
):
    root = write(auth_client, post_id)
    gone = write(auth_client, post_id, "지울 답글", root["id"])
    kept = write(auth_client, post_id, "숨길 답글", root["id"])
    auth_client.delete(f"/api/comments/{gone['id']}")
    set_status(engine, kept["id"], "hidden")

    [item] = replies(client, root["id"])["items"]
    assert item["id"] == kept["id"] and item["content"] is None and item["author"] is None
    assert replies(auth_client, root["id"])["items"][0]["content"] == "숨길 답글"
    assert roots(client, post_id)[0]["reply_count"] == 1


def test_blocked_authors_replies_and_threads_are_hidden(
    auth_client, other_client, third, client, post_id
):
    root = write(auth_client, post_id)
    write(other_client, post_id, "차단될 답글", root["id"])
    theirs = write(other_client, post_id, "차단될 원댓글")
    under = write(third, post_id, "그 아래 답글", theirs["id"])
    auth_client.put("/api/users/tester2/block")

    [listed] = roots(auth_client, post_id)
    assert listed["id"] == root["id"] and listed["reply_count"] == 0
    assert replies(auth_client, root["id"])["items"] == []
    assert auth_client.get(f"/api/comments/{theirs['id']}/replies").status_code == 404
    write(auth_client, post_id, reply_to=under["id"], expected=404)
    assert roots(client, post_id)[0]["reply_count"] == 1


def test_reply_notifies_target_and_post_author_once(auth_client, other_client, third, post_id):
    root = write(other_client, post_id)
    reply = write(third, post_id, "답글", root["id"])
    assert alerts(other_client) == [("reply", "tester3")]
    assert alerts(auth_client) == [("comment", "tester3")]

    # 답글에 답글을 달면 원댓글이 아니라 그 답글을 쓴 사람에게 간다.
    write(other_client, post_id, "답글의 답글", reply["id"])
    assert alerts(third) == [("reply", "tester2")]


def test_post_author_gets_one_alert_for_reply_to_own_comment(auth_client, other_client, post_id):
    root = write(auth_client, post_id)
    write(other_client, post_id, "답글", root["id"])
    assert alerts(auth_client) == [("reply", "tester2")]


def test_reply_alert_follows_comment_setting(auth_client, other_client, third, post_id):
    root = write(other_client, post_id)
    other_client.put("/api/me/notification-settings", json={"comment": False})
    write(third, post_id, "답글", root["id"])
    assert alerts(other_client) == []


def test_editing_root_keeps_reply_count(auth_client, post_id):
    root = write(auth_client, post_id)
    write(auth_client, post_id, "답글", root["id"])
    edited = auth_client.patch(f"/api/comments/{root['id']}", json={"content": "고침"}).json()
    assert edited["content"] == "고침" and edited["reply_count"] == 1


def test_event_has_parent_id(auth_client, engine, post_id):
    root = write(auth_client, post_id)
    write(auth_client, post_id, "답글", root["id"])
    with Session(engine) as session:
        stmt = select(EventOutbox).where(EventOutbox.event_type == "comment.created")
        events = session.scalars(stmt.order_by(EventOutbox.id)).all()
        assert [e.payload["parent_id"] for e in events] == [None, root["id"]]


def test_one_alert_per_person_in_reply_mention_comment_order(
    auth_client, other_client, third, new_client, post_id
):
    """답글 달기가 넣은 @아이디로 언급 알림까지 가지 않는다(#196)."""
    fourth = signed_up(new_client(), "tester4")
    root = write(other_client, post_id)
    write(third, post_id, "@tester2 @tester1 @tester4 같이 봐요", root["id"])

    assert alerts(other_client) == [("reply", "tester3")]
    assert alerts(fourth) == [("mention", "tester3")]
    # 글 작성자는 태그됐으므로 댓글 알림 대신 언급 알림 하나를 받는다.
    assert sorted(alerts(auth_client)) == [("comment", "tester2"), ("mention", "tester3")]


def test_reply_tag_does_not_bypass_comment_setting(auth_client, other_client, third, post_id):
    root = write(other_client, post_id)
    other_client.put("/api/me/notification-settings", json={"comment": False})
    write(third, post_id, "@tester2 답글", root["id"])
    assert alerts(other_client) == []
