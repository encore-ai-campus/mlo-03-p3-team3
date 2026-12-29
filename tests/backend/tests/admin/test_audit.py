from sqlalchemy import select
from sqlalchemy.orm import Session

from tests.helpers import set_user
from tmi_admin.modules.accounts.models import User
from tmi_admin.modules.admin.models import AuditLog


def test_audit_scope_and_filters(staff_client, staff_other, engine):
    path = "/api/admin/audit"
    with Session(engine) as db:
        for i, user in enumerate(db.scalars(select(User).order_by(User.id))):
            db.add(
                AuditLog(
                    actor_id=user.id,
                    action=("hide", "restore")[i],
                    target_type="post",
                    target_id=123,
                    before_state="active",
                    after_state="hidden",
                    reason="사유",
                    request_id=f"trace-{i}",
                )
            )
        db.commit()
    assert staff_client.get(path).status_code == 403
    set_user(engine, "tester1", role="operator")
    set_user(engine, "tester2", role="admin")
    entries = staff_client.get(path).json()["items"]
    assert len(entries) == 1 and entries[0]["actor"] == "tester1"
    assert staff_client.get(path + "?actor=tester2").json()["items"] == []
    assert staff_client.get(path + "?action=restore").json()["items"] == []
    result = staff_other.get(path + "?limit=1").json()
    assert result["items"][0]["action"] == "restore"
    assert (
        staff_other.get(path, params={"cursor": result["next_cursor"]}).json()["items"] == entries
    )
    assert (
        staff_other.get(path + "?actor=tester1&action=hide&target_type=post&target_id=123").json()[
            "items"
        ]
        == entries
    )
    assert staff_other.get(path + "?from=2099-01-01T00:00:00Z").json()["items"] == []
    assert staff_other.get(path + "?to=2000-01-01T00:00:00Z").json()["items"] == []
    assert staff_other.delete(path + "/1").status_code in (404, 405)
    set_user(engine, "tester2", role="analyst")
    assert staff_other.get(path).status_code == 403
