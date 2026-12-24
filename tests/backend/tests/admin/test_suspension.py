from datetime import UTC, datetime, timedelta
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from tests.helpers import set_user
from tmi_admin.modules.accounts.models import User
from tmi_admin.modules.admin.models import AuditLog
from tmi_admin.modules.events.models import EventOutbox


def test_suspend_and_release(staff_client, other_client, staff_other, engine):
    url = "/api/admin/actions"
    with Session(engine) as db:
        user_id = db.scalar(select(User.id).where(User.handle == "tester2"))
    headers = {"Idempotency-Key": str(uuid4())}
    payload = {
        "action_type": "suspend",
        "target_type": "user",
        "target_id": user_id,
        "reason": "검토 완료",
        "expires_at": (datetime.now(UTC) + timedelta(days=1)).isoformat(),
    }
    assert staff_client.post(url, json=payload, headers=headers).status_code == 403
    set_user(engine, "tester1", role="operator")
    assert staff_client.post(url, json=payload).status_code == 422
    response = staff_client.post(url, json=payload, headers=headers)
    assert response.status_code == 201
    assert staff_client.post(url, json=payload, headers=headers).json() == response.json()
    assert other_client.get("/api/auth/me").status_code == 401
    assert staff_other.get("/api/auth/me").status_code == 401
    with Session(engine) as db:
        assert db.get(User, user_id).status == "suspended"
        assert db.scalar(select(AuditLog)).after_state == "suspended"
        assert (
            len(
                db.scalars(
                    select(EventOutbox).where(EventOutbox.event_type == "moderation.action_applied")
                ).all()
            )
            == 1
        )
    payload.update(action_type="unsuspend", expires_at=None)
    assert staff_client.post(url, json=payload, headers=headers).status_code == 409
    headers["Idempotency-Key"] = str(uuid4())
    assert staff_client.post(url, json=payload, headers=headers).status_code == 201
    with Session(engine) as db:
        assert db.get(User, user_id).status == "active"


def test_privileged_account_protected(staff_client, engine):
    set_user(engine, "tester1", role="admin")
    with Session(engine) as db:
        user_id = db.scalar(select(User.id))
    payload = {
        "target_type": "user",
        "target_id": user_id,
        "action_type": "suspend",
        "reason": "테스트",
        "expires_at": (datetime.now(UTC) + timedelta(days=1)).isoformat(),
    }
    response = staff_client.post(
        "/api/admin/actions", json=payload, headers={"Idempotency-Key": str(uuid4())}
    )
    assert response.status_code == 403
