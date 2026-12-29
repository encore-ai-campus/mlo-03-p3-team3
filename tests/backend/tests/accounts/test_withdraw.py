from sqlalchemy import select
from sqlalchemy.orm import Session

from tests.helpers import PASSWORD
from tmi_sns.modules.accounts.models import User
from tmi_sns.modules.events.models import EventOutbox
from tmi_sns.modules.social.models import Follow


def test_withdraw_closes_account(auth_client, other_client, new_client, engine):
    second_device = new_client()
    login = {"email": "tester1@example.com", "password": PASSWORD}
    assert second_device.post("/api/auth/login", json=login).status_code == 200
    auth_client.put("/api/users/tester2/follow")
    other_client.put("/api/users/tester1/follow")

    response = auth_client.delete("/api/me")

    assert response.status_code == 204
    assert "tmi_session=" in response.headers["set-cookie"]
    assert auth_client.get("/api/auth/me").status_code == 401
    assert second_device.get("/api/auth/me").status_code == 401
    assert new_client().post("/api/auth/login", json=login).status_code == 401
    assert other_client.get("/api/users/tester1").status_code == 404
    with Session(engine) as session:
        user = session.scalar(select(User).where(User.handle == "tester1"))
        assert user.status == "withdrawn" and user.withdrawn_at is not None
        assert session.scalars(select(Follow)).all() == []
        event = session.scalar(
            select(EventOutbox).where(EventOutbox.event_type == "account.withdrawn")
        )
        assert event.payload == {"user_id": user.id}


def test_withdraw_requires_login(client):
    assert client.delete("/api/me").status_code == 401
