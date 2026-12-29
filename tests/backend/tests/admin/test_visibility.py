from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from tests.helpers import set_user
from tmi_admin.modules.admin.models import AuditLog


def test_visibility(auth_client, other_client, staff_client, engine):
    post_id = other_client.post(
        "/api/posts", json={"title": "시험 게시글", "content": "공개 확인"}
    ).json()["id"]
    path = f"/api/posts/{post_id}"
    set_user(engine, "tester1", role="operator")

    def change(action, target="post"):
        return staff_client.post(
            "/api/admin/actions",
            headers={"Idempotency-Key": str(uuid4())},
            json={
                "target_id": post_id,
                "target_type": target,
                "action_type": action,
                "reason": "검토 결과",
            },
        )

    assert change("hide", "user").status_code == 422
    assert change("restore").status_code == 409
    assert change("hide").status_code == 201
    assert auth_client.get(path).status_code == 404
    assert not auth_client.get("/api/posts").json()["items"]
    assert other_client.get(path).status_code == 200
    assert change("hide").status_code == 409
    assert change("restore").status_code == 201
    assert auth_client.get(path).status_code == 200
    assert other_client.delete(path).status_code == 204
    assert change("restore").status_code == 409
    assert change("hide").status_code == 409
    with Session(engine) as db:
        records = db.scalars(select(AuditLog).order_by(AuditLog.id)).all()
        assert [(a.before_state, a.after_state) for a in records] == [
            ("active", "hidden"),
            ("hidden", "active"),
        ]
