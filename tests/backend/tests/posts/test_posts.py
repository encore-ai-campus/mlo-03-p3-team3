from datetime import datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from tests.helpers import set_user
from tmi_sns.db.base import utcnow
from tmi_sns.modules.events.models import EventOutbox
from tmi_sns.modules.posts import events as posts_events
from tmi_sns.modules.posts.models import Post

BODY = {"title": "테스트 제목", "content": "테스트 본문"}


def create(client, **overrides) -> dict:
    response = client.post("/api/posts", json={**BODY, **overrides})
    assert response.status_code == 201, response.text
    return response.json()


def events(engine, event_type: str) -> list[EventOutbox]:
    with Session(engine) as session:
        return list(
            session.scalars(select(EventOutbox).where(EventOutbox.event_type == event_type))
        )


# ---- 작성 ----


def test_create_links_author_and_writes_outbox(auth_client, engine):
    post = create(auth_client, title="  제목  ")

    assert post["title"] == "제목"
    assert post["author"] == {"handle": "tester1", "nickname": "닉네임 tester1", "avatar_url": None}
    assert post["is_mine"] is True and post["status"] == "active" and post["warnings"] == []
    assert post["created_at"].endswith("Z")
    [event] = events(engine, "post.created")
    assert event.aggregate_id == post["id"]


def test_create_requires_login(client):
    response = client.post("/api/posts", json=BODY)
    assert response.status_code == 401


def test_suspended_member_cannot_write(auth_client, engine):
    set_user(engine, "tester1", status="suspended", suspended_until=utcnow() + timedelta(days=1))
    response = auth_client.post("/api/posts", json=BODY)
    assert response.status_code == 403
    assert response.json()["code"] == "ACCOUNT_SUSPENDED"


@pytest.mark.parametrize(
    "payload",
    [{"title": " ", "content": "본문"}, {"title": "제목"}, {"title": "x" * 101, "content": "본문"}],
)
def test_create_validates_input(auth_client, payload):
    assert auth_client.post("/api/posts", json=payload).status_code == 422


def test_create_is_rate_limited(auth_client):
    for _ in range(5):
        create(auth_client)
    response = auth_client.post("/api/posts", json=BODY)
    assert response.status_code == 429


def test_create_rolls_back_post_when_outbox_fails(auth_client, engine, monkeypatch):
    def broken_event(*args, **kwargs):
        raise RuntimeError("outbox down")

    monkeypatch.setattr(posts_events, "write_event", broken_event)
    with pytest.raises(RuntimeError):
        auth_client.post("/api/posts", json=BODY)

    with Session(engine) as session:
        assert session.scalar(select(func.count()).select_from(Post)) == 0
    assert events(engine, "post.created") == []


# ---- 상세 ----


def test_read_shows_post_to_anyone(auth_client, client):
    post = create(auth_client)
    response = client.get(f"/api/posts/{post['id']}")
    assert response.status_code == 200
    assert response.json()["is_mine"] is False
    assert response.json()["content"] == BODY["content"]


def test_hidden_post_is_visible_only_to_author(auth_client, other_client, engine):
    post = create(auth_client)
    with Session(engine) as session:
        session.execute(update(Post).values(status="hidden"))
        session.commit()

    assert auth_client.get(f"/api/posts/{post['id']}").status_code == 200
    assert other_client.get(f"/api/posts/{post['id']}").status_code == 404


def test_missing_post_returns_404(client):
    response = client.get("/api/posts/999")
    assert response.status_code == 404
    assert response.json() == {"detail": "게시글을 찾을 수 없습니다.", "code": "NOT_FOUND"}


# ---- 수정 ----


def test_edit_indicator_in_detail_and_feed(auth_client, other_client, staff_other, engine):
    post = create(auth_client)
    assert post["is_edited"] is False
    path = f"/api/posts/{post['id']}"

    # 작성 시각과 갱신 시각의 차이가 생기도록 테스트 게시물의 시각을 고정한다.
    with Session(engine) as session:
        original = session.get(Post, post["id"])
        original.created_at = original.updated_at = datetime(2026, 1, 1)
        session.commit()

    assert other_client.post(f"{path}/comments", json={"content": "댓글"}).status_code == 201
    assert other_client.put(f"{path}/like").status_code == 204
    detail = auth_client.get(path).json()
    assert detail["created_at"] != detail["updated_at"]
    assert detail["is_edited"] is False

    set_user(engine, "tester2", role="admin")
    for action_type in ("hide", "restore"):
        result = staff_other.post(
            "/api/admin/actions",
            json={
                "target_type": "post",
                "target_id": post["id"],
                "action_type": action_type,
                "reason": "수정 표시 회귀 테스트",
            },
            headers={"Idempotency-Key": str(uuid4())},
        )
        assert result.status_code == 201, result.text
        assert auth_client.get(path).json()["is_edited"] is False

    before = auth_client.get("/api/feed").json()["items"]
    assert [item["is_edited"] for item in before] == [False]
    edited = auth_client.patch(path, json={"content": "수정한 본문"})
    assert edited.status_code == 200 and edited.json()["is_edited"] is True
    assert auth_client.get(path).json()["is_edited"] is True
    after = auth_client.get("/api/feed").json()["items"]
    assert [item["is_edited"] for item in after] == [True]


def test_update_saves_only_submitted_fields(auth_client, engine):
    post = create(auth_client, title="처음 제목", content="처음 본문")

    response = auth_client.patch(f"/api/posts/{post['id']}", json={"title": "  수정한 제목  "})
    assert response.status_code == 200
    assert (response.json()["title"], response.json()["content"]) == ("수정한 제목", "처음 본문")

    auth_client.patch(f"/api/posts/{post['id']}", json={"content": "수정한 본문"})
    with Session(engine) as session:
        saved = session.get(Post, post["id"])
        assert (saved.title, saved.content, saved.version) == ("수정한 제목", "수정한 본문", 3)
    assert len(events(engine, "post.updated")) == 2


def test_update_by_other_member_is_forbidden(auth_client, other_client):
    post = create(auth_client)
    response = other_client.patch(f"/api/posts/{post['id']}", json={"title": "가로채기"})
    assert response.status_code == 403


def test_hidden_post_cannot_be_updated(auth_client, engine):
    post = create(auth_client)
    with Session(engine) as session:
        session.execute(update(Post).values(status="hidden"))
        session.commit()

    response = auth_client.patch(f"/api/posts/{post['id']}", json={"title": "새 제목"})
    assert response.status_code == 409
    assert response.json()["code"] == "INVALID_STATE"


@pytest.mark.parametrize("payload", [{}, {"title": "  "}, {"content": None}, {"id": 1}])
def test_update_rejects_invalid_payload(auth_client, payload):
    post = create(auth_client)
    assert auth_client.patch(f"/api/posts/{post['id']}", json=payload).status_code == 422


def test_update_requires_login(auth_client, client):
    post = create(auth_client)
    assert client.patch(f"/api/posts/{post['id']}", json={"title": "새 제목"}).status_code == 401


# ---- 삭제 ----


def test_delete_marks_post_deleted(auth_client, client, engine):
    other = create(auth_client)
    post = create(auth_client)

    response = auth_client.delete(f"/api/posts/{post['id']}")

    assert response.status_code == 204 and response.content == b""
    with Session(engine) as session:
        deleted = session.get(Post, post["id"])
        assert deleted.status == "deleted" and deleted.deleted_at is not None
        assert session.get(Post, other["id"]).status == "active"
    assert client.get(f"/api/posts/{post['id']}").status_code == 404
    assert len(events(engine, "post.deleted")) == 1


def test_delete_twice_returns_404(auth_client):
    post = create(auth_client)
    assert auth_client.delete(f"/api/posts/{post['id']}").status_code == 204
    assert auth_client.delete(f"/api/posts/{post['id']}").status_code == 404


def test_delete_by_other_member_is_forbidden(auth_client, other_client, engine):
    post = create(auth_client)
    assert other_client.delete(f"/api/posts/{post['id']}").status_code == 403
    with Session(engine) as session:
        assert session.get(Post, post["id"]).status == "active"


# ---- 최신 목록 ----


def test_list_pages_without_duplicates_when_times_tie(auth_client, engine):
    ids = [create(auth_client)["id"] for _ in range(5)]
    with Session(engine) as session:
        session.execute(update(Post).values(created_at=datetime(2026, 12, 18, 3, 0, 0)))
        session.commit()

    seen, cursor = [], None
    while True:
        params = {"limit": 2, **({"cursor": cursor} if cursor else {})}
        page = auth_client.get("/api/posts", params=params).json()
        seen += [item["id"] for item in page["items"]]
        cursor = page["next_cursor"]
        if cursor is None:
            break

    assert seen == sorted(ids, reverse=True)


def test_list_shows_only_active_posts(auth_client, client, engine):
    keep = create(auth_client)
    gone = create(auth_client)
    auth_client.delete(f"/api/posts/{gone['id']}")

    items = client.get("/api/posts").json()["items"]

    assert [item["id"] for item in items] == [keep["id"]]
    assert "content" not in items[0] and items[0]["excerpt"] == BODY["content"]


def test_list_limit_is_bounded(client):
    assert client.get("/api/posts", params={"limit": 51}).status_code == 422


def test_post_requires_author(engine):
    with Session(engine) as session:
        session.add(Post(title="글", content="작성자 없음"))
        with pytest.raises(IntegrityError):
            session.flush()


# ---- 배경색 (#190) ----


def test_background_color_is_saved_and_returned(auth_client, client):
    post = create(auth_client, background_color="#E8EEFF")
    plain = create(auth_client)

    assert post["background_color"] == "#e8eeff" and plain["background_color"] is None
    assert client.get(f"/api/posts/{post['id']}").json()["background_color"] == "#e8eeff"
    items = client.get("/api/feed").json()["items"]
    colors = {item["id"]: item["background_color"] for item in items}
    assert colors == {post["id"]: "#e8eeff", plain["id"]: None}


@pytest.mark.parametrize("color", ["", "red", "#fff", "#12345g", "#1234567", "#123456;", 1])
def test_rejects_invalid_background_color(auth_client, color):
    response = auth_client.post("/api/posts", json={**BODY, "background_color": color})
    assert response.status_code == 422


def test_update_background_color(auth_client):
    post = create(auth_client, background_color="#e8eeff")
    url = f"/api/posts/{post['id']}"

    assert auth_client.patch(url, json={"title": "새 제목"}).json()["background_color"] == "#e8eeff"
    changed = auth_client.patch(url, json={"background_color": "#123456"}).json()
    assert changed["background_color"] == "#123456"
    assert (
        auth_client.patch(url, json={"background_color": None}).json()["background_color"] is None
    )
