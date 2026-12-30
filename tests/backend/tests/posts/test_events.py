"""글·댓글·북마크가 바뀔 때 남는 이벤트 (docs/design/event-log.md)."""

import json
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from tests.contracts import FOLDER
from tests.helpers import set_user, signed_up
from tmi_admin.modules.admin.actions import service as actions_service
from tmi_admin.modules.posts import events as moderation_events
from tmi_sns.modules.events.models import EventOutbox
from tmi_sns.modules.posts import events as posts_events
from tmi_sns.modules.posts.models import Bookmark, Comment, Post


@pytest.fixture
def post(auth_client) -> dict:
    body = {"title": "제목", "content": "본문 #사진", "tags": ["여행"]}
    response = auth_client.post("/api/posts", json=body)
    assert response.status_code == 201, response.text
    return response.json()


@pytest.fixture
def operator(new_client, engine, staff_login):
    signed_up(new_client(), "operator1")
    set_user(engine, "operator1", role="operator")
    return staff_login("operator1")


def act(client, action: str, target_type: str, target_id: int):
    return client.post(
        "/api/admin/actions",
        headers={"Idempotency-Key": str(uuid4())},
        json={
            "target_id": target_id,
            "target_type": target_type,
            "action_type": action,
            "reason": "검토 결과",
        },
    )


def comment_on(client, post_id: int, content="댓글", **body) -> dict:
    response = client.post(f"/api/posts/{post_id}/comments", json={"content": content, **body})
    assert response.status_code == 201, response.text
    return response.json()


def logged(engine, prefix: str) -> list[EventOutbox]:
    with Session(engine) as session:
        stmt = select(EventOutbox).where(EventOutbox.event_type.startswith(prefix))
        return list(session.scalars(stmt.order_by(EventOutbox.id)))


def required_fields(event: EventOutbox) -> set[str]:
    """형식 파일이 정한 payload 필드."""
    path = FOLDER / f"{event.event_type}.v{event.schema_version}.json"
    schema = json.loads(path.read_text(encoding="utf-8"))
    name = schema["properties"]["payload"]["$ref"].rsplit("/", 1)[1]
    return set(schema["$defs"][name]["required"])


# ---- 게시글 ----


def test_post_created_carries_whole_post(post, engine):
    [event] = logged(engine, "post.")

    assert (event.event_type, event.schema_version) == ("post.created", 2)
    assert (event.aggregate_type, event.aggregate_id) == ("post", post["id"])
    author_id = event.payload["author_id"]
    assert isinstance(author_id, int)
    assert event.payload == {
        "post_id": post["id"],
        "author_id": author_id,
        "status": "active",
        "version": 1,
        "title": "제목",
        "content": "본문 #사진",
        "tags": ["여행", "사진"],
        "created_at": post["created_at"],
        "updated_at": post["updated_at"],
    }


def test_post_updated_carries_state_after_change(auth_client, post, engine):
    """제목만 고쳐도 본문과 태그까지 모두 담는다."""
    edited = auth_client.patch(f"/api/posts/{post['id']}", json={"title": "새 제목"}).json()

    payload = logged(engine, "post.")[-1].payload
    assert payload["title"] == "새 제목" and payload["content"] == "본문 #사진"
    assert payload["tags"] == ["여행", "사진"]
    assert payload["version"] == 2
    assert payload["updated_at"] == edited["updated_at"]


def test_post_updated_carries_new_tags(auth_client, post, engine):
    auth_client.patch(f"/api/posts/{post['id']}", json={"content": "다시 #바다"})
    assert logged(engine, "post.")[-1].payload["tags"] == ["바다"]


def test_hide_restore_delete_leave_one_post_event_each(auth_client, operator, post, engine):
    assert act(operator, "hide", "post", post["id"]).status_code == 201
    assert act(operator, "restore", "post", post["id"]).status_code == 201
    assert auth_client.delete(f"/api/posts/{post['id']}").status_code == 204

    created, hidden, restored, deleted = logged(engine, "post.")
    assert [e.event_type for e in (hidden, restored, deleted)] == [
        "post.hidden",
        "post.restored",
        "post.deleted",
    ]
    # 공개가 아니면 내용을 비운다. 컨슈머는 이 값으로 사본을 덮어쓴다.
    for event, status in ((hidden, "hidden"), (deleted, "deleted")):
        assert event.payload["status"] == status
        assert event.payload["title"] is None and event.payload["content"] is None
        assert event.payload["tags"] == []
    assert restored.payload["status"] == "active"
    for field in ("title", "content", "tags"):
        assert restored.payload[field] == created.payload[field]


def test_warning_leaves_no_post_event(operator, post, engine):
    assert act(operator, "warn", "post", post["id"]).status_code == 201
    assert [e.event_type for e in logged(engine, "post.")] == ["post.created"]


# ---- 댓글·대댓글 ----


def test_reply_event_points_to_root_comment(auth_client, other_client, post, engine):
    root = comment_on(auth_client, post["id"], "원댓글")
    reply = comment_on(other_client, post["id"], "답글", reply_to_id=root["id"])
    nested = comment_on(auth_client, post["id"], "답글의 답글", reply_to_id=reply["id"])

    events = logged(engine, "comment.")
    assert [e.payload["parent_id"] for e in events] == [None, root["id"], root["id"]]
    assert events[-1].schema_version == 2
    assert events[-1].payload == {
        "comment_id": nested["id"],
        "post_id": post["id"],
        "parent_id": root["id"],
        "author_id": events[0].payload["author_id"],
        "status": "active",
        "version": 1,
        "content": "답글의 답글",
        "created_at": nested["created_at"],
        "updated_at": nested["updated_at"],
    }


def test_comment_changes_always_have_post_id(auth_client, operator, post, engine):
    """post_id가 파티션 키라 모든 댓글 이벤트에 있어야 한다."""
    comment = comment_on(auth_client, post["id"])
    path = f"/api/comments/{comment['id']}"
    assert auth_client.patch(path, json={"content": "고침"}).status_code == 200
    assert act(operator, "hide", "comment", comment["id"]).status_code == 201
    assert act(operator, "restore", "comment", comment["id"]).status_code == 201
    assert auth_client.delete(path).status_code == 204

    events = logged(engine, "comment.")
    assert [(e.event_type, e.payload["status"], e.payload["content"]) for e in events] == [
        ("comment.created", "active", "댓글"),
        ("comment.updated", "active", "고침"),
        ("comment.hidden", "hidden", None),
        ("comment.restored", "active", "고침"),
        ("comment.deleted", "deleted", None),
    ]
    assert {e.payload["post_id"] for e in events} == {post["id"]}
    assert [e.payload["version"] for e in events] == [1, 2, 3, 4, 4]
    assert logged(engine, "post.")[-1].event_type == "post.created"


# ---- 북마크 ----


def test_bookmark_events_only_when_changed(other_client, post, engine):
    path = f"/api/posts/{post['id']}/bookmark"
    for _ in range(2):
        assert other_client.put(path).status_code == 204
    for _ in range(2):
        assert other_client.delete(path).status_code == 204

    added, removed = logged(engine, "bookmark.")
    assert [added.event_type, removed.event_type] == ["bookmark.added", "bookmark.removed"]
    assert added.payload == removed.payload
    assert set(added.payload) == {"user_id", "post_id"}
    assert added.payload["post_id"] == added.aggregate_id == post["id"]


# ---- 형식과 트랜잭션 ----


def test_logged_events_match_contract_files(auth_client, operator, post, engine):
    comment = comment_on(auth_client, post["id"])
    auth_client.patch(f"/api/comments/{comment['id']}", json={"content": "고침"})
    auth_client.patch(f"/api/posts/{post['id']}", json={"title": "고침"})
    auth_client.put(f"/api/posts/{post['id']}/bookmark")
    auth_client.delete(f"/api/posts/{post['id']}/bookmark")
    for kind, target_id in (("comment", comment["id"]), ("post", post["id"])):
        act(operator, "hide", kind, target_id)
        act(operator, "restore", kind, target_id)
    auth_client.delete(f"/api/comments/{comment['id']}")
    auth_client.delete(f"/api/posts/{post['id']}")

    events = [e for p in ("post.", "comment.", "bookmark.") for e in logged(engine, p)]
    assert len({e.event_type for e in events}) == 12
    for event in events:
        assert set(event.payload) == required_fields(event), event.event_type


def broken(*args, **kwargs):
    raise RuntimeError("outbox down")


def test_change_is_cancelled_when_event_fails(auth_client, operator, post, engine, monkeypatch):
    comment = comment_on(auth_client, post["id"])
    before = len(logged(engine, ""))
    monkeypatch.setattr(posts_events, "write_event", broken)
    monkeypatch.setattr(moderation_events, "write_event", broken)
    requests = (
        lambda: auth_client.patch(f"/api/posts/{post['id']}", json={"title": "고침"}),
        lambda: auth_client.patch(f"/api/comments/{comment['id']}", json={"content": "고침"}),
        lambda: auth_client.put(f"/api/posts/{post['id']}/bookmark"),
        lambda: act(operator, "hide", "post", post["id"]),
        lambda: act(operator, "hide", "comment", comment["id"]),
    )
    for request in requests:
        with pytest.raises(RuntimeError):
            request()

    with Session(engine) as session:
        saved, saved_comment = session.get(Post, post["id"]), session.get(Comment, comment["id"])
        assert (saved.title, saved.status, saved.version) == ("제목", "active", 1)
        assert (saved_comment.content, saved_comment.status) == ("댓글", "active")
        assert session.scalars(select(Bookmark)).all() == []
    assert len(logged(engine, "")) == before


def test_event_is_cancelled_when_change_fails(auth_client, operator, post, engine, monkeypatch):
    """글 이벤트를 남긴 뒤 실패해도 이벤트만 남지 않는다."""
    monkeypatch.setattr(actions_service, "write_event", broken)
    with pytest.raises(RuntimeError):
        act(operator, "hide", "post", post["id"])
    assert [e.event_type for e in logged(engine, "post.")] == ["post.created"]


# ---- 반응한 글의 노출 번호 ----


def test_reactions_carry_the_impression_the_screen_showed(auth_client, post, engine):
    url, seen = f"/api/posts/{post['id']}", str(uuid4())
    assert auth_client.put(f"{url}/like", json={"impression_id": seen}).status_code == 204
    assert auth_client.put(f"{url}/bookmark", json={"impression_id": seen}).status_code == 204
    comment_on(auth_client, post["id"], impression_id=seen)

    for name in ("like.added", "bookmark.added", "comment.created"):
        [event] = logged(engine, name)
        assert event.payload["impression_id"] == seen, name


@pytest.mark.parametrize("body", [None, {}, {"impression_id": None}, {"impression_id": "틀린 값"}])
def test_reactions_work_without_a_usable_impression(auth_client, post, engine, body):
    """기록에만 쓰는 번호라 없거나 틀려도 반응은 받고, 빈 값은 이벤트에 넣지 않는다."""
    url = f"/api/posts/{post['id']}"
    assert auth_client.put(f"{url}/like", json=body).status_code == 204
    assert auth_client.put(f"{url}/bookmark", json=body).status_code == 204
    comment_on(auth_client, post["id"], **(body or {}))

    for name in ("like.added", "bookmark.added", "comment.created"):
        [event] = logged(engine, name)
        assert "impression_id" not in event.payload, name


def test_taking_back_a_reaction_has_no_impression(auth_client, post, engine):
    url, seen = f"/api/posts/{post['id']}", {"impression_id": str(uuid4())}
    for what in ("like", "bookmark"):
        auth_client.put(f"{url}/{what}", json=seen)
        assert auth_client.delete(f"{url}/{what}").status_code == 204
        assert "impression_id" not in logged(engine, f"{what}.removed")[0].payload
