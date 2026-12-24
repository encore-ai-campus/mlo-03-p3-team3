from datetime import datetime, timedelta

import pytest
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from tests.helpers import set_user, signed_up
from tmi_sns.db.base import utcnow
from tmi_sns.modules.events.models import EventOutbox
from tmi_sns.modules.social.models import Block, Follow
from tmi_sns.modules.social.service import blocked_user_ids


def event_types(engine) -> list[str]:
    with Session(engine) as session:
        return [e.event_type for e in session.scalars(select(EventOutbox).order_by(EventOutbox.id))]


def handles(page: dict) -> list[str]:
    return [item["handle"] for item in page["items"]]


# ---- 프로필 ----


def test_public_profile_counts_and_flags(auth_client, other_client, client):
    auth_client.post("/api/posts", json={"title": "제목", "content": "본문"})
    assert other_client.put("/api/users/tester1/follow").status_code == 204

    anonymous = client.get("/api/users/tester1").json()
    assert anonymous["post_count"] == 1 and anonymous["follower_count"] == 1
    assert anonymous["followed_by_me"] is False and "email" not in anonymous

    mine = other_client.get("/api/users/tester1").json()
    assert mine["followed_by_me"] is True and mine["blocked_by_me"] is False


def test_profile_of_missing_or_withdrawn_user_is_404(auth_client, client, engine):
    assert client.get("/api/users/nobody").status_code == 404
    set_user(engine, "tester1", status="withdrawn", withdrawn_at=utcnow())
    assert client.get("/api/users/tester1").status_code == 404


def test_profile_hidden_from_user_i_blocked_but_visible_to_me(auth_client, other_client):
    assert auth_client.put("/api/users/tester2/block").status_code == 204

    assert other_client.get("/api/users/tester1").status_code == 404
    seen = auth_client.get("/api/users/tester2")
    assert seen.status_code == 200 and seen.json()["blocked_by_me"] is True


def test_update_profile(auth_client):
    response = auth_client.patch(
        "/api/me/profile", json={"nickname": "  새 닉네임 ", "bio": "소개"}
    )
    assert response.status_code == 200
    assert (response.json()["nickname"], response.json()["bio"]) == ("새 닉네임", "소개")


@pytest.mark.parametrize("payload", [{}, {"nickname": ""}, {"bio": "x" * 161}, {"handle": "x"}])
def test_update_profile_validates(auth_client, payload):
    assert auth_client.patch("/api/me/profile", json=payload).status_code == 422


def test_update_profile_requires_login(client):
    assert client.patch("/api/me/profile", json={"bio": "x"}).status_code == 401


# ---- 팔로우 ----


def test_follow_is_idempotent_and_records_event_once(auth_client, new_client, engine):
    signed_up(new_client(), "tester3")
    for _ in range(2):
        assert auth_client.put("/api/users/tester3/follow").status_code == 204
    for _ in range(2):
        assert auth_client.delete("/api/users/tester3/follow").status_code == 204

    types = event_types(engine)
    assert types.count("follow.created") == 1 and types.count("follow.removed") == 1


def test_cannot_follow_self(auth_client):
    response = auth_client.put("/api/users/tester1/follow")
    assert response.status_code == 422 and response.json()["code"] == "SELF_FOLLOW"


def test_cannot_follow_across_block(auth_client, other_client):
    auth_client.put("/api/users/tester2/block")
    assert auth_client.put("/api/users/tester2/follow").status_code == 403
    # 상대 입장에서는 나를 차단한 사람이 보이지 않는다.
    assert other_client.put("/api/users/tester1/follow").status_code == 404


def test_follow_requires_login_and_active(auth_client, other_client, client, engine):
    assert client.put("/api/users/tester2/follow").status_code == 401
    set_user(engine, "tester1", status="suspended", suspended_until=utcnow() + timedelta(days=1))
    response = auth_client.put("/api/users/tester2/follow")
    assert response.status_code == 403 and response.json()["code"] == "ACCOUNT_SUSPENDED"


def test_followers_and_following_pages(auth_client, new_client, engine):
    for name in ("fan_a", "fan_b", "fan_c"):
        fan = signed_up(new_client(), name)
        assert fan.put("/api/users/tester1/follow").status_code == 204
    with Session(engine) as session:
        session.execute(update(Follow).values(created_at=datetime(2026, 12, 18, 3, 0, 0)))
        session.commit()

    first = auth_client.get("/api/users/tester1/followers", params={"limit": 2}).json()
    second = auth_client.get(
        "/api/users/tester1/followers", params={"limit": 2, "cursor": first["next_cursor"]}
    ).json()
    assert handles(first) + handles(second) == ["fan_c", "fan_b", "fan_a"]
    assert second["next_cursor"] is None

    following = auth_client.get("/api/users/fan_a/following").json()
    assert handles(following) == ["tester1"]


def test_follower_list_hides_blocked_users(auth_client, other_client, new_client):
    fan = signed_up(new_client(), "fan_a")
    fan.put("/api/users/tester2/follow")
    auth_client.put("/api/users/tester2/follow")
    auth_client.put("/api/users/fan_a/block")

    # 내가 차단한 fan_a만 빠지고 나 자신은 보인다.
    assert handles(auth_client.get("/api/users/tester2/followers").json()) == ["tester1"]
    assert set(handles(other_client.get("/api/users/tester2/followers").json())) == {
        "fan_a",
        "tester1",
    }


# ---- 차단 ----


def test_block_removes_follows_both_ways(auth_client, other_client, engine):
    auth_client.put("/api/users/tester2/follow")
    other_client.put("/api/users/tester1/follow")

    assert auth_client.put("/api/users/tester2/block").status_code == 204
    assert auth_client.put("/api/users/tester2/block").status_code == 204

    with Session(engine) as session:
        assert session.scalars(select(Follow)).all() == []
        assert len(session.scalars(select(Block)).all()) == 1
    assert event_types(engine).count("block.created") == 1


def test_unblock_and_block_list(auth_client, other_client, engine):
    auth_client.put("/api/users/tester2/block")
    assert handles(auth_client.get("/api/me/blocks").json()) == ["tester2"]

    assert auth_client.delete("/api/users/tester2/block").status_code == 204
    assert auth_client.delete("/api/users/tester2/block").status_code == 204
    assert handles(auth_client.get("/api/me/blocks").json()) == []
    assert event_types(engine).count("block.removed") == 1


def test_cannot_block_self(auth_client):
    response = auth_client.put("/api/users/tester1/block")
    assert response.status_code == 422 and response.json()["code"] == "SELF_BLOCK"


def test_suspended_member_can_still_block(auth_client, other_client, engine):
    set_user(engine, "tester1", status="suspended", suspended_until=utcnow() + timedelta(days=1))
    assert auth_client.put("/api/users/tester2/block").status_code == 204


def test_blocked_user_ids_is_two_way(auth_client, other_client, engine):
    auth_client.put("/api/users/tester2/block")
    with Session(engine) as session:
        from tmi_sns.modules.accounts.models import User

        ids = dict(session.execute(select(User.handle, User.id)).all())
        assert blocked_user_ids(session, ids["tester1"]) == {ids["tester2"]}
        assert blocked_user_ids(session, ids["tester2"]) == {ids["tester1"]}
        assert blocked_user_ids(session, None) == set()


# ---- 게시물 차단 필터 ----


def test_posts_hidden_across_block(auth_client, other_client, client):
    post = auth_client.post("/api/posts", json={"title": "제목", "content": "본문"}).json()
    other_client.put("/api/users/tester1/block")

    assert other_client.get(f"/api/posts/{post['id']}").status_code == 404
    assert auth_client.get(f"/api/posts/{post['id']}").status_code == 200
    assert other_client.get("/api/posts").json()["items"] == []
    assert [i["id"] for i in client.get("/api/posts").json()["items"]] == [post["id"]]
