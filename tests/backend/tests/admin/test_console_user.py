from sqlalchemy import select
from sqlalchemy.orm import Session

from tests.helpers import set_user
from tmi_admin.modules.accounts.models import User
from tmi_admin.modules.admin.models import AuditLog


def test_console_user(staff_client, other_client, staff_other, engine):
    set_user(engine, "tester1", role="operator")
    other_client.post("/api/posts", json={"title": "시험", "content": "본문"})
    with Session(engine) as db:
        user = db.scalar(select(User).where(User.handle == "tester2"))
        db.add(
            AuditLog(
                actor_id=user.id,
                action="unsuspend",
                target_type="user",
                target_id=user.id,
                before_state="suspended",
                after_state="active",
                reason="사유",
                request_id="123",
            )
        )
        db.commit()
    result = staff_client.get("/api/admin/users/tester2").json()
    assert result["post_count"] == 1 and result["history"][0]["action"] == "unsuspend"
    assert "actor_id" not in str(result) and "email" not in str(result)
    assert staff_other.get("/api/admin/users/tester1").status_code == 403
