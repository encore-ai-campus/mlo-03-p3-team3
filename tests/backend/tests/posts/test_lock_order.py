"""같은 글에 좋아요와 댓글이 동시에 와도 실패하지 않게 잠그는 순서를 지킨다 (#237).

SQLite는 행 잠금이 없어 교착을 재현하지 못한다. 대신 글을 먼저 잠그고 나서 쓰는지 확인한다.
실제 동시 요청은 MariaDB에서 확인했다.
"""

from uuid import uuid4

import pytest
from sqlalchemy import event, select
from sqlalchemy.orm import Session

from tests.helpers import set_user
from tmi_sns.modules.posts.models import Hashtag


@pytest.fixture
def steps(engine):
    """요청 하나가 잠그고 쓴 표의 순서. 잠금은 '잠금 posts', 쓰기는 'INSERT comments'처럼 남는다."""
    seen: list[str] = []

    def locked(state) -> None:
        if state.is_select and state.statement._for_update_arg is not None:
            seen.append(f"잠금 {state.bind_mapper.local_table.name}")

    def written(_conn, _cursor, statement, *_args) -> None:
        words = statement.split()
        if words[0] == "UPDATE":
            seen.append(f"UPDATE {words[1]}")
        elif words[0] in ("INSERT", "DELETE"):
            seen.append(f"{words[0]} {words[2]}")

    event.listen(Session, "do_orm_execute", locked)
    event.listen(engine, "before_cursor_execute", written)
    yield seen
    event.remove(Session, "do_orm_execute", locked)


def first(steps: list[str]) -> str:
    """글·댓글·좋아요를 처음 건드린 단계."""
    return next(s for s in steps if s.split()[1] in ("posts", "comments", "post_likes"))


def test_post_is_locked_before_likes_and_comments(
    auth_client, other_client, staff_client, engine, steps
):
    post_id = auth_client.post("/api/posts", json={"title": "글", "content": "본문"}).json()["id"]
    comments = f"/api/posts/{post_id}/comments"
    root = other_client.post(comments, json={"content": "댓글"}).json()["id"]
    set_user(engine, "tester1", role="admin")
    hide = {"target_type": "comment", "target_id": root, "action_type": "hide", "reason": "시험"}
    requests = {
        "좋아요": lambda: other_client.put(f"/api/posts/{post_id}/like"),
        "좋아요 취소": lambda: other_client.delete(f"/api/posts/{post_id}/like"),
        "댓글": lambda: other_client.post(comments, json={"content": "하나 더"}),
        "답글": lambda: auth_client.post(comments, json={"content": "답", "reply_to_id": root}),
        "관리자 숨김": lambda: staff_client.post(
            "/api/admin/actions", json=hide, headers={"Idempotency-Key": str(uuid4())}
        ),
        "댓글 삭제": lambda: other_client.delete(f"/api/comments/{root}"),
    }
    for name, send in requests.items():
        steps.clear()
        response = send()
        assert response.status_code < 300, (name, response.text)
        assert first(steps) == "잠금 posts", (name, steps)


def test_repeated_like_is_counted_once(auth_client, other_client):
    post_id = auth_client.post("/api/posts", json={"title": "글", "content": "본문"}).json()["id"]
    for _ in range(3):
        assert other_client.put(f"/api/posts/{post_id}/like").status_code == 204
    assert other_client.get(f"/api/posts/{post_id}").json()["like_count"] == 1


# ---- 해시태그: 다른 글의 태그 저장을 막지 않는다 (#302) ----


def tag_deletes(engine) -> list[str]:
    seen: list[str] = []

    @event.listens_for(engine, "before_cursor_execute")
    def written(_conn, _cursor, statement, *_args) -> None:
        if statement.startswith("DELETE FROM post_hashtags"):
            seen.append(statement)

    return seen


def test_tags_are_saved_without_deleting_by_post_alone(auth_client, engine):
    """글 번호만으로 지우면 MariaDB가 주변 빈 구간을 잠가, 동시에 올라온 글이 교착으로 실패한다."""
    deletes = tag_deletes(engine)
    body = {"title": "글", "content": "본문"}
    tagged = auth_client.post("/api/posts", json={**body, "tags": ["여행", "사진"]}).json()["id"]
    plain = auth_client.post("/api/posts", json=body).json()["id"]
    assert deletes == []

    def tags_after(post_id: int, tags: list[str]) -> list[str]:
        assert auth_client.patch(f"/api/posts/{post_id}", json={"tags": tags}).status_code == 200
        return auth_client.get(f"/api/posts/{post_id}").json()["tags"]

    assert tags_after(plain, ["여행"]) == ["여행"]
    assert deletes == []
    assert tags_after(tagged, ["바다", "여행"]) == ["바다", "여행"]
    assert len(deletes) == 1 and "hashtag_id IN" in deletes[0]
    assert tags_after(tagged, []) == []


def test_post_is_locked_before_its_tags_change(auth_client, steps):
    post_id = auth_client.post(
        "/api/posts", json={"title": "글", "content": "본문", "tags": ["여행"]}
    ).json()["id"]
    steps.clear()
    auth_client.patch(f"/api/posts/{post_id}", json={"tags": ["바다"]})
    assert steps[0] == "잠금 posts" and "DELETE post_hashtags" in steps


def test_new_tags_are_created_in_name_order(auth_client, engine):
    tags = ["하늘", "가을", "바다"]
    post = auth_client.post("/api/posts", json={"title": "글", "content": "본문", "tags": tags})
    assert post.json()["tags"] == tags
    with Session(engine) as db:
        assert db.scalars(select(Hashtag.name).order_by(Hashtag.id)).all() == sorted(tags)
