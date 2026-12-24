from datetime import timedelta

import pytest
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from tests.helpers import PASSWORD, set_user, signup_payload
from tmi_sns.db.base import utcnow
from tmi_sns.modules.accounts.models import TermsAgreement, User, UserSession
from tmi_sns.modules.events.models import EventOutbox


def test_signup_creates_account_and_logs_in(client, engine):
    response = client.post(
        "/api/auth/signup", json=signup_payload("tmi_kim", email="  Kim@Example.COM ")
    )

    assert response.status_code == 201
    assert response.json() == {"handle": "tmi_kim", "nickname": "닉네임 tmi_kim"}
    cookie = response.headers["set-cookie"]
    assert "tmi_session=" in cookie and "HttpOnly" in cookie and "Path=/api" in cookie

    me = client.get("/api/auth/me")
    assert me.status_code == 200
    assert me.json()["email"] == "kim@example.com"
    assert me.json()["role"] == "member"
    assert "password_hash" not in me.text

    with Session(engine) as session:
        user = session.scalar(select(User).where(User.handle == "tmi_kim"))
        assert user.password_hash.startswith("scrypt$") and PASSWORD not in user.password_hash
        assert {a.terms_type for a in session.scalars(select(TermsAgreement))} == {
            "terms",
            "privacy",
        }
        event = session.scalar(
            select(EventOutbox).where(EventOutbox.event_type == "account.created")
        )
        assert event.payload == {"user_id": user.id}


@pytest.mark.parametrize(
    ("overrides", "code"),
    [
        ({"email": "Tester1@example.com"}, "EMAIL_TAKEN"),
        ({"email": "new@example.com", "handle": "tester1"}, "HANDLE_TAKEN"),
    ],
)
def test_signup_rejects_duplicates(auth_client, client, overrides, code):
    payload = signup_payload("other", **overrides)
    response = client.post("/api/auth/signup", json=payload)
    assert response.status_code == 409
    assert response.json()["code"] == code


@pytest.mark.parametrize(
    "overrides",
    [
        {"handle": "Bad-Handle"},
        {"handle": "ab"},
        {"password": "short"},
        {"email": "not-an-email"},
        {"nickname": "   "},
        {"agreements": [{"type": "terms", "version": "2026-12"}]},
        {"role": "admin"},
    ],
)
def test_signup_validates_input(client, overrides):
    response = client.post("/api/auth/signup", json=signup_payload("valid_name", **overrides))
    assert response.status_code == 422


def test_login_sets_cookie_and_returns_me(auth_client, client):
    response = client.post(
        "/api/auth/login", json={"email": "tester1@example.com", "password": PASSWORD}
    )
    assert response.status_code == 200
    assert response.json()["handle"] == "tester1"
    assert client.get("/api/auth/me").status_code == 200


def test_login_hides_whether_account_exists(auth_client, client):
    wrong = client.post(
        "/api/auth/login", json={"email": "tester1@example.com", "password": "nope-nope"}
    )
    missing = client.post(
        "/api/auth/login", json={"email": "ghost@example.com", "password": "nope-nope"}
    )
    assert wrong.status_code == missing.status_code == 401
    assert wrong.json() == missing.json()
    assert wrong.json()["code"] == "INVALID_CREDENTIALS"


def test_login_failures_are_rate_limited(auth_client, client):
    body = {"email": "tester1@example.com", "password": "wrong-pass"}
    for _ in range(5):
        assert client.post("/api/auth/login", json=body).status_code == 401

    blocked = client.post("/api/auth/login", json={**body, "password": PASSWORD})
    assert blocked.status_code == 429
    assert blocked.json()["code"] == "RATE_LIMITED"
    assert int(blocked.headers["retry-after"]) > 0


def test_me_requires_login(client):
    response = client.get("/api/auth/me")
    assert response.status_code == 401
    assert response.json()["code"] == "AUTH_REQUIRED"


def test_logout_revokes_session_and_is_repeatable(auth_client):
    assert auth_client.post("/api/auth/logout").status_code == 204
    assert auth_client.get("/api/auth/me").status_code == 401
    assert auth_client.post("/api/auth/logout").status_code == 204


def test_expired_session_returns_session_expired(auth_client, engine):
    with Session(engine) as session:
        session.execute(update(UserSession).values(expires_at=utcnow() - timedelta(seconds=1)))
        session.commit()

    response = auth_client.get("/api/auth/me")
    assert response.status_code == 401
    assert response.json()["code"] == "SESSION_EXPIRED"


def test_withdrawn_account_cannot_log_in(auth_client, client, engine):
    set_user(engine, "tester1", status="withdrawn", withdrawn_at=utcnow())

    assert auth_client.get("/api/auth/me").status_code == 401
    response = client.post(
        "/api/auth/login", json={"email": "tester1@example.com", "password": PASSWORD}
    )
    assert response.status_code == 401


def test_suspended_account_can_log_in_and_sees_status(auth_client, client, engine):
    until = utcnow() + timedelta(days=3)
    set_user(engine, "tester1", status="suspended", suspended_until=until)

    response = client.post(
        "/api/auth/login", json={"email": "tester1@example.com", "password": PASSWORD}
    )
    assert response.status_code == 200
    assert response.json()["status"] == "suspended"
    assert response.json()["suspended_until"].endswith("Z")


def test_suspension_ends_without_batch_job(auth_client, engine):
    set_user(engine, "tester1", status="suspended", suspended_until=utcnow() - timedelta(minutes=1))

    me = auth_client.get("/api/auth/me").json()
    assert me["status"] == "active" and me["suspended_until"] is None


def test_password_change_revokes_other_sessions(auth_client, new_client):
    other_device = new_client()
    login = {"email": "tester1@example.com", "password": PASSWORD}
    assert other_device.post("/api/auth/login", json=login).status_code == 200

    response = auth_client.patch(
        "/api/me/password",
        json={"current_password": PASSWORD, "new_password": "brand-new-pass"},
    )

    assert response.status_code == 204
    assert auth_client.get("/api/auth/me").status_code == 200
    assert other_device.get("/api/auth/me").status_code == 401
    relogin = new_client().post(
        "/api/auth/login", json={"email": "tester1@example.com", "password": "brand-new-pass"}
    )
    assert relogin.status_code == 200


def test_password_change_checks_current_password(auth_client):
    response = auth_client.patch(
        "/api/me/password",
        json={"current_password": "wrong-pass", "new_password": "brand-new-pass"},
    )
    assert response.status_code == 422
    assert response.json()["code"] == "INVALID_PASSWORD"
