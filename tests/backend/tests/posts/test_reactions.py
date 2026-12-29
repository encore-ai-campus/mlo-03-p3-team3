from datetime import datetime, timedelta

import pytest
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from tests.helpers import set_user
from tmi_sns.db.base import utcnow
from tmi_sns.modules.events.models import EventOutbox
from tmi_sns.modules.posts.models import Comment, Hashtag, Post
from tmi_sns.modules.posts.tags import collect_tags, normalize_tag


def create(client, **body) -> dict:
    response = client.post("/api/posts", json={"title": "제목", "content": "본문", **body})
    assert response.status_code == 201, response.text
    return response.json()


def count_events(engine, event_type: str) -> int:
    with Session(engine) as session:
        return len(
            session.scalars(select(EventOutbox).where(EventOutbox.event_type == event_type)).all()
        )


def set_post(engine, post_id: int, **values) -> None:
    with Session(engine) as session:
        session.execute(update(Post).where(Post.id == post_id).values(**values))
        session.commit()


# ---- 댓글 ----


def test_comment_create_list_and_count(auth_client, other_client, client, engine):
    post = create(auth_client)

    response = other_client.post(f"/api/posts/{post['id']}/comments", json={"content": " 첫 댓글 "})
    assert response.status_code == 201
    comment = response.json()
    assert comment["content"] == "첫 댓글" and comment["author"]["handle"] == "tester2"
    assert comment["is_mine"] is True
    other_client.post(f"/api/posts/{post['id']}/comments", json={"content": "둘째"})

    page = client.get(f"/api/posts/{post['id']}/comments").json()
    assert [c["content"] for c in page["items"]] == ["첫 댓글", "둘째"]
    assert client.get(f"/api/posts/{post['id']}").json()["comment_count"] == 2
    assert count_events(engine, "comment.created") == 2


def test_comment_pages_oldest_first_without_duplicates(auth_client, engine):
    post = create(auth_client)
    ids = [
        auth_client.post(f"/api/posts/{post['id']}/comments", json={"content": f"c{i}"}).json()[
            "id"
        ]
        for i in range(5)
    ]
    with Session(engine) as session:
        session.execute(update(Comment).values(created_at=datetime(2026, 12, 18, 3, 0, 0)))
        session.commit()

    seen, cursor = [], None
    while True:
        params = {"limit": 2, **({"cursor": cursor} if cursor else {})}
        page = auth_client.get(f"/api/posts/{post['id']}/comments", params=params).json()
        seen += [c["id"] for c in page["items"]]
        if not (cursor := page["next_cursor"]):
            break
    assert seen == ids


def test_comment_validation_and_auth(auth_client, client):
    post = create(auth_client)
    url = f"/api/posts/{post['id']}/comments"
    assert client.post(url, json={"content": "x"}).status_code == 401
    assert auth_client.post(url, json={"content": "  "}).status_code == 422
    assert auth_client.post(url, json={"content": "x" * 501}).status_code == 422
    assert auth_client.post("/api/posts/999/comments", json={"content": "x"}).status_code == 404


def test_cannot_comment_on_hidden_post(auth_client, engine):
    post = create(auth_client)
    set_post(engine, post["id"], status="hidden")
    response = auth_client.post(f"/api/posts/{post['id']}/comments", json={"content": "x"})
    assert response.status_code == 409 and response.json()["code"] == "INVALID_STATE"


def test_comment_edit_and_delete_by_author_only(auth_client, other_client, client, engine):
    post = create(auth_client)
    comment = other_client.post(
        f"/api/posts/{post['id']}/comments", json={"content": "원래"}
    ).json()
    url = f"/api/comments/{comment['id']}"

    assert auth_client.patch(url, json={"content": "가로채기"}).status_code == 403
    assert auth_client.delete(url).status_code == 403
    edited = other_client.patch(url, json={"content": "고친 댓글"})
    assert edited.status_code == 200 and edited.json()["content"] == "고친 댓글"

    assert other_client.delete(url).status_code == 204
    assert other_client.delete(url).status_code == 404
    [placeholder] = client.get(f"/api/posts/{post['id']}/comments").json()["items"]
    assert placeholder["status"] == "deleted"
    assert placeholder["content"] is None and placeholder["author"] is None
    assert client.get(f"/api/posts/{post['id']}").json()["comment_count"] == 0
    assert count_events(engine, "comment.updated") == 1
    assert count_events(engine, "comment.deleted") == 1


def test_hidden_comment_shows_content_only_to_author(auth_client, other_client, engine):
    post = create(auth_client)
    comment = other_client.post(
        f"/api/posts/{post['id']}/comments", json={"content": "숨길 글"}
    ).json()
    with Session(engine) as session:
        session.execute(update(Comment).values(status="hidden"))
        session.commit()

    [for_author] = other_client.get(f"/api/posts/{post['id']}/comments").json()["items"]
    [for_others] = auth_client.get(f"/api/posts/{post['id']}/comments").json()["items"]
    assert for_author["content"] == "숨길 글" and for_others["content"] is None
    response = other_client.patch(f"/api/comments/{comment['id']}", json={"content": "x"})
    assert response.status_code == 409


def test_comments_from_blocked_users_are_excluded(auth_client, other_client, new_client):
    from tests.helpers import signed_up

    post = create(auth_client)
    third = signed_up(new_client(), "tester3")
    other_client.post(f"/api/posts/{post['id']}/comments", json={"content": "tester2"})
    third.post(f"/api/posts/{post['id']}/comments", json={"content": "tester3"})
    auth_client.put("/api/users/tester3/block")

    items = auth_client.get(f"/api/posts/{post['id']}/comments").json()["items"]
    assert [c["content"] for c in items] == ["tester2"]
    # 차단당한 쪽은 글 자체를 볼 수 없다.
    assert third.get(f"/api/posts/{post['id']}/comments").status_code == 404


def test_comment_rate_limit(auth_client):
    post = create(auth_client)
    url = f"/api/posts/{post['id']}/comments"
    for _ in range(20):
        assert auth_client.post(url, json={"content": "x"}).status_code == 201
    assert auth_client.post(url, json={"content": "x"}).status_code == 429


# ---- 좋아요 ----


def test_like_is_idempotent_and_counts(auth_client, other_client, engine):
    post = create(auth_client)
    url = f"/api/posts/{post['id']}/like"

    for _ in range(2):
        assert other_client.put(url).status_code == 204
    detail = other_client.get(f"/api/posts/{post['id']}").json()
    assert detail["like_count"] == 1 and detail["liked_by_me"] is True
    assert auth_client.get(f"/api/posts/{post['id']}").json()["liked_by_me"] is False

    for _ in range(2):
        assert other_client.delete(url).status_code == 204
    assert other_client.get(f"/api/posts/{post['id']}").json()["like_count"] == 0
    assert count_events(engine, "like.added") == 1 and count_events(engine, "like.removed") == 1


def test_like_requires_visible_active_post(auth_client, other_client, client, engine):
    post = create(auth_client)
    assert client.put(f"/api/posts/{post['id']}/like").status_code == 401
    assert other_client.put("/api/posts/999/like").status_code == 404
    set_post(engine, post["id"], status="hidden")
    assert other_client.put(f"/api/posts/{post['id']}/like").status_code == 404
    assert auth_client.put(f"/api/posts/{post['id']}/like").status_code == 409


def test_suspended_member_cannot_like_but_can_unlike(auth_client, other_client, engine):
    post = create(auth_client)
    other_client.put(f"/api/posts/{post['id']}/like")
    set_user(engine, "tester2", status="suspended", suspended_until=utcnow() + timedelta(days=1))
    assert other_client.delete(f"/api/posts/{post['id']}/like").status_code == 204
    assert other_client.put(f"/api/posts/{post['id']}/like").status_code == 403


# ---- 해시태그 ----


@pytest.mark.parametrize(
    ("raw", "expected"),
    [("#점심", "점심"), ("  Ｌｕｎｃｈ ", "lunch"), ("#", None), ("x" * 51, None)],
)
def test_normalize_tag(raw, expected):
    assert normalize_tag(raw) == expected


def test_collect_tags_merges_field_and_body_up_to_five():
    tags = collect_tags("본문 #맛집 #점심 #a #b #c #d", ["점심", "Lunch"])
    assert [name for name, _ in tags] == ["점심", "lunch", "맛집", "a", "b"]


def test_post_tags_are_saved_and_listed(auth_client, client, engine):
    post = create(auth_client, content="오늘 #점심 #맛집", tags=["Lunch"])
    assert post["tags"] == ["lunch", "점심", "맛집"]
    create(auth_client, content="다른 글 #점심")
    create(auth_client, content="태그 없음")

    page = client.get("/api/tags/%23점심/posts").json()
    assert len(page["items"]) == 2 and page["items"][0]["tags"] == ["점심"]
    assert client.get("/api/tags/없는태그/posts").json()["items"] == []
    with Session(engine) as session:
        statuses = set(session.scalars(select(Hashtag.review_status)))
        assert statuses == {"pending"}


def test_update_recomputes_tags(auth_client):
    post = create(auth_client, content="본문 #하나")
    url = f"/api/posts/{post['id']}"

    assert auth_client.patch(url, json={"content": "본문 #둘"}).json()["tags"] == ["둘"]
    assert auth_client.patch(url, json={"tags": ["셋"]}).json()["tags"] == ["셋", "둘"]
    assert auth_client.patch(url, json={"title": "제목만"}).json()["tags"] == ["셋", "둘"]


def test_too_many_tags_in_field_is_rejected(auth_client):
    response = auth_client.post(
        "/api/posts", json={"title": "t", "content": "c", "tags": list("abcdef")}
    )
    assert response.status_code == 422
