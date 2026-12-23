"""같은 글에 좋아요와 댓글이 동시에 와도 실패하지 않게 잠그는 순서를 지킨다 (#237).

SQLite는 행 잠금이 없어 교착을 재현하지 못한다. 대신 글을 먼저 잠그고 나서 쓰는지 확인한다.
실제 동시 요청은 MariaDB에서 확인했다.
"""

from uuid import uuid4

import pytest
from sqlalchemy import event
from sqlalchemy.orm import Session

from tests.helpers import set_user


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


def test_post_is_locked_before_likes_and_comments(auth_client, other_client, engine, steps):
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
        "관리자 숨김": lambda: auth_client.post(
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
