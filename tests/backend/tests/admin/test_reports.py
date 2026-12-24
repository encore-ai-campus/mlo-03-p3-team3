from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from tests.helpers import set_user
from tmi_admin.modules.admin.models import AuditLog
from tmi_admin.modules.moderation.models import Incident, Report


def report_post(auth_client, other_client, staff_client, engine):
    post_id = other_client.post(
        "/api/posts", json={"title": "신고 제목", "content": "민감한 본문"}
    ).json()["id"]
    payload = {
        "target_type": "post",
        "target_id": post_id,
        "reason_code": "spam",
        "detail": "검토 요청",
    }
    report_id = auth_client.post("/api/reports", json=payload).json()["id"]
    assert staff_client.get("/api/admin/reports").status_code == 403
    set_user(engine, "tester1", role="operator")
    return post_id, report_id


@pytest.mark.parametrize("action,expected", [("hide", "actioned"), ("dismiss", "dismissed")])
def test_manual_review(
    auth_client, other_client, staff_client, staff_other, engine, action, expected
):
    post_id, report_id = report_post(auth_client, other_client, staff_client, engine)
    path = f"/api/admin/reports/{report_id}/review"
    queue = staff_client.get("/api/admin/reports?status=received").json()["items"]
    assert queue[0]["id"] == report_id and "reporter_id" not in queue[0]
    case = staff_client.post(path).json()
    assert case["mine"] and case["status"] == "in_review"
    assert "민감한 본문" not in str(case)
    assert staff_client.post(path).status_code == 409
    incident = case["id"]
    url = f"/api/admin/incidents/{incident}"
    assert (
        staff_client.get(url + "?reveal=true").json()["content_preview"]["content"] == "민감한 본문"
    )
    payload = {
        "incident_id": incident,
        "action_type": action,
        "reason": "검토 완료",
        "target_type": "post" if action == "hide" else "incident",
        "target_id": post_id if action == "hide" else incident,
    }

    def act(client, key, **changes):
        return client.post(
            "/api/admin/actions", json={**payload, **changes}, headers={"Idempotency-Key": key}
        )

    set_user(engine, "tester2", role="admin")
    assert act(staff_other, str(uuid4())).status_code == 403
    assert act(staff_client, str(uuid4()), target_id=9999).status_code in (409, 422)
    key = str(uuid4())
    response = act(staff_client, key)
    assert response.status_code == 201
    assert act(staff_client, key).json() == response.json()
    assert act(staff_client, str(uuid4())).status_code == 409
    assert staff_client.get(url).json()["status"] == expected
    report = auth_client.get("/api/me/reports").json()["items"][0]
    assert report["status"] == expected and report["resolved_at"]
    assert auth_client.get(f"/api/posts/{post_id}").status_code == (
        404 if action == "hide" else 200
    )
    with Session(engine) as db:
        assert db.scalars(select(AuditLog.action).order_by(AuditLog.id)).all() == [
            "review",
            "reveal",
            action,
        ]


def test_open_case_requires_assignment(auth_client, other_client, staff_client, engine):
    post_id, report_id = report_post(auth_client, other_client, staff_client, engine)
    with Session(engine) as db:
        case = Incident(target_type="post", target_id=post_id)
        db.add(case)
        db.flush()
        case_id = case.id
        db.get(Report, report_id).incident_id = case_id
        db.commit()
    url = f"/api/admin/incidents/{case_id}"
    payload = {
        "target_type": "incident",
        "target_id": case_id,
        "incident_id": case_id,
        "action_type": "dismiss",
        "reason": "오인 신고",
    }
    assert (
        staff_client.post(
            "/api/admin/actions", json=payload, headers={"Idempotency-Key": str(uuid4())}
        ).status_code
        == 409
    )
    assignment = {"assignee": "me", "status": "in_review"}
    assert staff_client.patch(url, json=assignment).status_code == 200
    assert staff_client.patch(url, json=assignment).status_code == 409
    assert (
        staff_client.get("/api/admin/reports?status=in_review").json()["items"][0]["id"]
        == report_id
    )
    assert other_client.delete(f"/api/posts/{post_id}").status_code == 204
    assert "민감한 본문" not in staff_client.get(url + "?reveal=true").text
