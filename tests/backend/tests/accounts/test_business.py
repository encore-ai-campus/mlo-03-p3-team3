"""광고용 계정 전환 (#219·#220)."""

import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from tests.helpers import set_user
from tmi_sns.modules.accounts.models import BusinessProfile, User

PATH = "/api/me/business-profile"
BODY = {
    "type": "business",
    "category": "photographer",
    "public_email": "Hello@Example.com",
    "public_phone": "02-123-4567",
    "website": "example.com/shop",
    "show_contact": True,
}


def convert(api, **changes):
    return api.post(PATH, json=BODY | changes)


def public(api) -> dict | None:
    response = api.get("/api/users/tester1")
    assert response.status_code == 200
    return response.json()["business"]


def test_convert_read_and_edit(auth_client):
    assert auth_client.get("/api/auth/me").json()["account_type"] == "personal"
    assert auth_client.get(PATH).status_code == 404
    assert auth_client.patch(PATH, json={"type": "creator"}).status_code == 404

    created = convert(auth_client)
    assert created.status_code == 201, created.text
    saved = created.json()
    assert saved["public_email"] == "hello@example.com"
    assert saved["website"] == "https://example.com/shop"
    assert saved["show_category"] is True
    assert auth_client.get(PATH).json() == saved
    assert auth_client.get("/api/auth/me").json()["account_type"] == "business"

    again = convert(auth_client, type="creator")
    assert (again.status_code, again.json()["code"]) == (409, "ALREADY_BUSINESS")

    changed = auth_client.patch(PATH, json={"type": "creator", "public_phone": " "})
    assert changed.status_code == 200
    assert changed.json() == saved | {
        "type": "creator",
        "public_phone": None,
        "updated_at": changed.json()["updated_at"],
    }
    assert auth_client.get("/api/auth/me").json()["account_type"] == "creator"


def test_contacts_are_optional_and_login_email_is_never_filled(auth_client, other_client):
    created = auth_client.post(PATH, json={"type": "creator", "category": "etc"})
    assert created.status_code == 201
    body = created.json()
    assert body["public_email"] is body["public_phone"] is body["website"] is None
    assert body["show_contact"] is False
    auth_client.patch(PATH, json={"show_contact": True})
    assert public(other_client) == {
        "type": "creator",
        "category": "etc",
        "website": None,
        "contact": None,
    }
    assert "tester1@example.com" not in other_client.get("/api/users/tester1").text


def test_public_profile_shows_only_what_owner_opened(auth_client, other_client, client):
    assert public(other_client) is None
    convert(auth_client)
    assert public(other_client) == {
        "type": "business",
        "category": "photographer",
        "website": "https://example.com/shop",
        "contact": {"email": "hello@example.com", "phone": "02-123-4567"},
    }
    # 로그인하지 않으면 연락처를 주지 않는다.
    assert public(client)["contact"] is None
    assert "hello@example.com" not in client.get("/api/users/tester1").text

    auth_client.patch(PATH, json={"show_category": False, "show_contact": False})
    hidden = other_client.get("/api/users/tester1")
    assert hidden.json()["business"]["category"] is None
    assert hidden.json()["business"]["contact"] is None
    assert "photographer" not in hidden.text and "hello@example.com" not in hidden.text
    assert auth_client.get(PATH).json()["category"] == "photographer"


@pytest.mark.parametrize(
    "changes",
    [
        {"type": "personal"},
        {"category": "사진작가"},
        {"category": None},
        {"public_email": "not-an-email"},
        {"public_phone": "전화 주세요"},
        {"public_phone": "123"},
        {"website": "javascript:alert(1)"},
        {"website": "javascript://example.com/%0aalert(1)"},
        {"website": "ftp://example.com"},
        {"website": "https://user@example.com"},
        {"website": "https://exa mple.com"},
        {"website": "localhost"},
        {"website": "https://example.com/" + "a" * 250},
        {"user_id": 2},
    ],
)
def test_rejects_bad_values(auth_client, changes):
    assert convert(auth_client, **changes).status_code == 422
    assert auth_client.get(PATH).status_code == 404
    assert convert(auth_client).status_code == 201
    assert auth_client.patch(PATH, json=changes).status_code == 422


@pytest.mark.parametrize("website", ["http://example.com", "https://example.com:8443/a?b=c"])
def test_accepts_web_addresses(auth_client, website):
    assert convert(auth_client, website=website).json()["website"] == website


def test_requires_login_and_active_account(client, auth_client, engine):
    assert client.get(PATH).status_code == 401
    assert convert(client).status_code == 401
    set_user(engine, "tester1", status="suspended")
    assert convert(auth_client).status_code == 403
    set_user(engine, "tester1", status="active")
    convert(auth_client)
    set_user(engine, "tester1", status="suspended")
    assert auth_client.patch(PATH, json={"type": "creator"}).status_code == 403
    assert auth_client.get(PATH).status_code == 200


def test_turned_off_account_is_personal_and_can_convert_again(auth_client, other_client, engine):
    convert(auth_client)
    with Session(engine) as db:
        db.query(BusinessProfile).one().status = "off"
        db.commit()
    assert auth_client.get("/api/auth/me").json()["account_type"] == "personal"
    assert auth_client.get(PATH).status_code == 404 and public(other_client) is None
    fresh = auth_client.post(PATH, json={"type": "creator", "category": "writer"})
    assert fresh.status_code == 201 and fresh.json()["public_email"] is None


def test_withdrawal_clears_public_contacts(auth_client, engine):
    convert(auth_client)
    assert auth_client.delete("/api/me").status_code == 204
    with Session(engine) as db:
        row = db.query(BusinessProfile).one()
        assert row.public_email is row.public_phone is row.website is None


def test_database_rejects_unknown_type_and_second_row(auth_client, engine):
    with Session(engine) as db:
        user_id = db.query(User.id).scalar()
    for values in ({"type": "shop"}, {"status": "paused"}):
        with Session(engine) as db, pytest.raises(IntegrityError):
            row = {"user_id": user_id, "type": "business", "category": "etc"} | values
            db.add(BusinessProfile(**row))
            db.commit()
