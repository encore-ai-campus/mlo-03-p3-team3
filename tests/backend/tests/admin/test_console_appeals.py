from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from tests.helpers import set_user, signed_up
from tmi_admin.modules.moderation.models import Action


def test_review(
    staff_client, auth_client, other_client, staff_other, new_client, staff_login, engine
):
    signed_up(new_client(), "reviewer")
    reviewer = staff_login("reviewer")
    set_user(engine, "reviewer", role="operator")
    set_user(engine, "tester1", role="admin")
    pid = other_client.post("/api/posts", json={"title": "글제목", "content": "본문"}).json()["id"]
    payload = {"target_type": "post", "action_type": "hide", "reason": "검토", "target_id": pid}
    action = staff_client.post(
        "/api/admin/actions", json=payload, headers={"Idempotency-Key": str(uuid4())}
    ).json()
    appeal = other_client.post(
        "/api/appeals", json={"action_id": action["id"], "reason": "재심 요청"}
    ).json()
    url = "/api/admin/appeals"
    assert staff_other.get(url).status_code == 403
    assert reviewer.get(url).json()["items"][0]["can_review"]
    url += f"/{appeal['id']}"
    body = {"status": "reversed", "decision_note": "검토 후 복원"}
    assert staff_client.patch(url, json=body).status_code == 403
    for _ in range(2):
        assert reviewer.patch(url, json=body).status_code == 200
    assert reviewer.patch(url, json={**body, "status": "upheld"}).status_code == 409
    assert auth_client.get(f"/api/posts/{pid}").status_code == 200
    with Session(engine) as db:
        assert db.scalars(
            select(Action.reverts_action_id).where(Action.action_type == "restore")
        ).all() == [action["id"]]


def test_quality_batch_and_fallback(staff_client, engine, monkeypatch):
    from tmi_admin.modules.admin.appeals import service

    path = "/api/admin/quality"
    assert staff_client.get(path).status_code == 403
    set_user(engine, "tester1", role="operator")
    assert staff_client.get(path).json() == {"policies": {}}

    def analytics(db, sql, **params):
        if "pipeline_runs" in sql:
            return [{"partition_dt": params["day"]}]
        assert (params["end"] - params["start"]).days == 7
        return [dict(rule_code="N01", incidents=3, hits=5, confirmed=1, false_positive=1)]

    monkeypatch.setattr(service, "analytics", analytics)
    data = staff_client.get(path).json()
    assert data["through"]
    assert data["policies"]["N01"] == dict(incidents=3, hits=5, actioned=1, dismissed=1)
