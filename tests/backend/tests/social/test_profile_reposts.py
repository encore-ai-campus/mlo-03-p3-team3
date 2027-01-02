"""프로필의 리포스트 탭과 글의 리포스트 수 (#729)."""

from datetime import timedelta

import pytest
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from tests.helpers import signed_up
from tmi_sns.db.base import utcnow
from tmi_sns.modules.accounts.models import User
from tmi_sns.modules.posts.models import Post, Repost


@pytest.fixture
def posts(auth_client, other_client, new_client, engine) -> list[int]:
    """writer의 글 세 개를 tester2가 차례로 리포스트했다. 마지막 글은 tester3도 했다."""
    for handle in ("writer", "tester3"):
        signed_up(new_client(), handle)
    with Session(engine) as session:
        ids = dict(session.execute(select(User.handle, User.id)).all())
        rows = [Post(author_id=ids["writer"], title=f"글 {n}", content="본문") for n in range(3)]
        session.add_all(rows)
        session.flush()
        now = utcnow()
        for n, post in enumerate(rows):
            when = now - timedelta(hours=9 - n)
            session.add(Repost(user_id=ids["tester2"], post_id=post.id, created_at=when))
        session.add(Repost(user_id=ids["tester3"], post_id=rows[2].id, created_at=now))
        session.commit()
        return [post.id for post in rows]


def listed(client, handle="tester2", **params):
    response = client.get(f"/api/users/{handle}/reposts", params=params)
    assert response.status_code == 200, response.text
    return response.json()


def test_newest_reposts_first_for_members_and_guests(auth_client, client, posts):
    for reader in (auth_client, client):
        page = listed(reader)
        assert [item["id"] for item in page["items"]] == posts[::-1]
        assert {item["author"]["handle"] for item in page["items"]} == {"writer"}
    first = listed(client, limit=2)
    rest = listed(client, limit=2, cursor=first["next_cursor"])
    assert [item["id"] for item in rest["items"]] == posts[:1] and rest["next_cursor"] is None


@pytest.mark.parametrize("status", ["hidden", "deleted", "ad"])
def test_posts_that_cannot_be_seen_are_left_out(client, engine, posts, status):
    with Session(engine) as session:
        session.execute(update(Post).where(Post.id == posts[1]).values(status=status))
        session.commit()
    assert [item["id"] for item in listed(client)["items"]] == [posts[2], posts[0]]


def test_blocks_hide_the_tab_and_the_posts(auth_client, other_client, posts):
    auth_client.put("/api/users/writer/block")
    assert listed(auth_client)["items"] == []
    auth_client.delete("/api/users/writer/block")
    auth_client.put("/api/users/tester2/block")
    assert listed(auth_client)["items"] == []
    other_client.put("/api/users/tester1/block")
    assert auth_client.get("/api/users/tester2/reposts").status_code == 404


@pytest.mark.parametrize("days_left,others", [(None, 0), (1, 0), (-1, 3)])
def test_reposts_of_a_suspended_member_are_left_out(
    auth_client, other_client, client, engine, posts, days_left, others
):
    """정지된 동안에는 본인만 본다. 본인은 취소할 수 있어야 한다."""
    with Session(engine) as session:
        until = None if days_left is None else utcnow() + timedelta(days=days_left)
        session.execute(
            update(User)
            .where(User.handle == "tester2")
            .values(status="suspended", suspended_until=until)
        )
        session.commit()
    for reader, seen in ((auth_client, others), (client, others), (other_client, 3)):
        assert len(listed(reader)["items"]) == seen


def test_a_withdrawn_member_has_no_tab(client, engine, posts):
    with Session(engine) as session:
        session.execute(update(User).where(User.handle == "tester2").values(status="withdrawn"))
        session.commit()
    assert client.get("/api/users/tester2/reposts").status_code == 404


def test_the_number_of_reposts_is_in_lists_and_the_post(auth_client, client, posts):
    counts = {item["id"]: item["repost_count"] for item in client.get("/api/feed").json()["items"]}
    assert [counts[post] for post in posts] == [1, 1, 2]
    assert client.get(f"/api/posts/{posts[2]}").json()["repost_count"] == 2
