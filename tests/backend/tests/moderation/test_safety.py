import uuid
from datetime import timedelta

import pytest
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from tests.helpers import set_user, signed_up
from tmi_sns.db.base import utcnow
from tmi_sns.modules.accounts.models import User
from tmi_sns.modules.events.models import EventOutbox
from tmi_sns.modules.moderation.models import Action, Report
from tmi_sns.modules.posts.models import Post


def create_post(client) -> int:
    response = client.post("/api/posts", json={"title": "제목", "content": "본문"})
    assert response.status_code == 201
    return response.json()["id"]


def user_id(engine, handle: str) -> int:
    with Session(engine) as session:
        return session.scalar(select(User.id).where(User.handle == handle))


def apply_action(engine, action_type: str, target_type: str, target_id: int, **extra) -> int:
    """관리자 API(W5) 전까지 운영 조치를 테스트에서 직접 기록한다(BE-SAFE-05)."""
    with Session(engine) as session:
        operator = session.scalar(select(User.id).order_by(User.id))
        action = Action(
            operator_id=operator,
            action_type=action_type,
            target_type=target_type,
            target_id=target_id,
            reason="운영 정책 위반",
            idempotency_key=str(uuid.uuid4()),
            **extra,
        )
        session.add(action)
        session.commit()
        return action.id


def report(client, **body):
    return client.post("/api/reports", json={"reason_code": "spam", **body})


# ---- 신고 ----


def test_report_post_and_list_mine(auth_client, other_client, engine):
    post_id = create_post(auth_client)

    response = report(other_client, target_type="post", target_id=post_id, detail="광고 도배")

    assert response.status_code == 201 and response.json()["status"] == "received"
    [mine] = other_client.get("/api/me/reports").json()["items"]
    assert (mine["target_type"], mine["target_id"], mine["status"]) == ("post", post_id, "received")
    assert auth_client.get("/api/me/reports").json()["items"] == []
    with Session(engine) as session:
        event = session.scalar(
            select(EventOutbox).where(EventOutbox.event_type == "report.created")
        )
        assert event.payload["target_id"] == post_id


def test_report_user_by_handle_and_comment(auth_client, other_client):
    post_id = create_post(auth_client)
    comment = auth_client.post(f"/api/posts/{post_id}/comments", json={"content": "댓글"}).json()

    assert report(other_client, target_type="user", target_handle="tester1").status_code == 201
    assert report(other_client, target_type="comment", target_id=comment["id"]).status_code == 201


def test_duplicate_open_report_is_rejected_until_resolved(auth_client, other_client, engine):
    post_id = create_post(auth_client)
    assert report(other_client, target_type="post", target_id=post_id).status_code == 201

    again = report(other_client, target_type="post", target_id=post_id, reason_code="abuse")
    assert again.status_code == 409 and again.json()["code"] == "DUPLICATE_REPORT"

    with Session(engine) as session:
        session.execute(update(Report).values(status="dismissed", resolved_at=utcnow()))
        session.commit()
    assert report(other_client, target_type="post", target_id=post_id).status_code == 201


def test_duplicate_report_blocked_by_db_constraint(auth_client, other_client, engine):
    """앱 검사를 건너뛴 동시 요청도 유일 제약(active_marker)이 막는다."""
    post_id = create_post(auth_client)
    reporter = user_id(engine, "tester2")
    with Session(engine) as session:
        session.add(
            Report(reporter_id=reporter, target_type="post", target_id=post_id, reason_code="spam")
        )
        session.commit()
        session.add(
            Report(reporter_id=reporter, target_type="post", target_id=post_id, reason_code="spam")
        )
        with pytest.raises(IntegrityError):
            session.commit()


def test_cannot_report_self_or_own_post(auth_client):
    post_id = create_post(auth_client)
    for body in (
        {"target_type": "post", "target_id": post_id},
        {"target_type": "user", "target_handle": "tester1"},
    ):
        response = report(auth_client, **body)
        assert response.status_code == 422 and response.json()["code"] == "SELF_REPORT"


@pytest.mark.parametrize(
    "body",
    [
        {"target_type": "post"},
        {"target_type": "user", "target_id": 1},
        {"target_type": "post", "target_id": 1, "reason_code": "boring"},
        {"target_type": "post", "target_id": 1, "detail": "x" * 501},
        {"target_type": "group", "target_id": 1},
    ],
)
def test_report_validates_input(other_client, body):
    assert (
        other_client.post("/api/reports", json={"reason_code": "spam", **body}).status_code == 422
    )


def test_report_target_must_be_visible(auth_client, other_client):
    post_id = create_post(auth_client)
    auth_client.put("/api/users/tester2/block")

    assert report(other_client, target_type="post", target_id=post_id).status_code == 404
    assert report(other_client, target_type="post", target_id=999).status_code == 404
    assert report(other_client, target_type="user", target_handle="tester1").status_code == 404


def test_report_requires_login_and_is_rate_limited(auth_client, new_client, client):
    assert report(client, target_type="user", target_handle="tester1").status_code == 401
    reporter = signed_up(new_client(), "reporter")
    post_ids = [create_post(auth_client) for _ in range(5)]
    with_limit = []
    for i in range(21):
        with_limit.append(
            report(reporter, target_type="post", target_id=post_ids[i % 5], reason_code="spam")
        )
    # 같은 대상 중복(409)도 시도로 센다. 21번째는 빈도 제한.
    assert with_limit[-1].status_code == 429


def test_suspended_member_can_report(auth_client, other_client, engine):
    post_id = create_post(auth_client)
    set_user(engine, "tester2", status="suspended", suspended_until=utcnow() + timedelta(days=1))
    assert report(other_client, target_type="post", target_id=post_id).status_code == 201


# ---- 나에게 적용된 조치·이의제기 ----


def test_my_moderation_lists_actions_on_my_content(auth_client, other_client, engine):
    post_id = create_post(auth_client)
    me = user_id(engine, "tester1")
    hide = apply_action(engine, "hide", "post", post_id)
    suspend = apply_action(engine, "suspend", "user", me, expires_at=utcnow() + timedelta(days=3))
    apply_action(engine, "warn", "user", user_id(engine, "tester2"))

    items = auth_client.get("/api/me/moderation").json()["items"]

    assert [i["action_id"] for i in items] == [suspend, hide]
    assert all(i["appealable"] and i["appeal_status"] is None for i in items)
    assert items[0]["expires_at"].endswith("Z")
    assert "operator_id" not in str(items)


def test_appeal_once_per_action(auth_client, engine):
    post_id = create_post(auth_client)
    action_id = apply_action(engine, "hide", "post", post_id)

    response = auth_client.post(
        "/api/appeals", json={"action_id": action_id, "reason": "오해입니다"}
    )
    assert response.status_code == 201 and response.json()["status"] == "received"
    again = auth_client.post("/api/appeals", json={"action_id": action_id, "reason": "다시"})
    assert again.status_code == 409 and again.json()["code"] == "DUPLICATE_APPEAL"

    [item] = auth_client.get("/api/me/moderation").json()["items"]
    assert item["appealable"] is False and item["appeal_status"] == "received"
    [appeal] = auth_client.get("/api/me/appeals").json()["items"]
    assert appeal["action_id"] == action_id
    with Session(engine) as session:
        assert session.scalar(
            select(EventOutbox).where(EventOutbox.event_type == "moderation.appealed")
        )


def test_cannot_appeal_others_or_non_appealable_actions(auth_client, other_client, engine):
    post_id = create_post(auth_client)
    hide = apply_action(engine, "hide", "post", post_id)
    restore = apply_action(engine, "restore", "post", post_id)

    assert (
        other_client.post("/api/appeals", json={"action_id": hide, "reason": "x"}).status_code
        == 404
    )
    assert (
        auth_client.post("/api/appeals", json={"action_id": 999, "reason": "x"}).status_code == 404
    )
    response = auth_client.post("/api/appeals", json={"action_id": restore, "reason": "x"})
    assert response.status_code == 409 and response.json()["code"] == "INVALID_STATE"
    assert (
        auth_client.post("/api/appeals", json={"action_id": hide, "reason": " "}).status_code == 422
    )


def test_suspended_member_can_appeal(auth_client, engine):
    me = user_id(engine, "tester1")
    action_id = apply_action(engine, "suspend", "user", me, expires_at=utcnow() + timedelta(days=1))
    set_user(engine, "tester1", status="suspended", suspended_until=utcnow() + timedelta(days=1))

    assert auth_client.post("/api/posts", json={"title": "t", "content": "c"}).status_code == 403
    response = auth_client.post(
        "/api/appeals", json={"action_id": action_id, "reason": "해제 요청"}
    )
    assert response.status_code == 201


# ---- 숨김·정지 반영 (BE-SAFE-05) ----


def test_hidden_post_and_suspension_are_reflected(auth_client, other_client, client, engine):
    post_id = create_post(auth_client)
    with Session(engine) as session:
        session.execute(update(Post).where(Post.id == post_id).values(status="hidden"))
        session.commit()

    assert client.get(f"/api/posts/{post_id}").status_code == 404
    assert client.get("/api/feed").json()["items"] == []
    assert auth_client.get(f"/api/posts/{post_id}").status_code == 200
    assert other_client.put(f"/api/posts/{post_id}/like").status_code == 404

    set_user(engine, "tester1", status="suspended", suspended_until=utcnow() + timedelta(days=1))
    assert (
        auth_client.post(f"/api/posts/{post_id}/comments", json={"content": "x"}).status_code == 403
    )
    assert auth_client.get("/api/auth/me").json()["status"] == "suspended"
