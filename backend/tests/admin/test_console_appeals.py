from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.moderation.models import Action
from tests.helpers import set_user, signed_up


def test_review(auth_client, other_client, new_client, engine):
    reviewer = signed_up(new_client(), "reviewer")
    set_user(engine, "reviewer", role="operator")
    set_user(engine, "tester1", role="admin")
    pid = other_client.post("/api/posts", json={"title": "글제목", "content": "본문"}).json()["id"]
    payload = {"target_type": "post", "action_type": "hide", "reason": "검토", "target_id": pid}
    action = auth_client.post(
        "/api/admin/actions", json=payload, headers={"Idempotency-Key": str(uuid4())}
    ).json()
    appeal = other_client.post(
        "/api/appeals", json={"action_id": action["id"], "reason": "재심 요청"}
    ).json()
    url = "/api/admin/appeals"
    assert other_client.get(url).status_code == 403
    assert reviewer.get(url).json()["items"][0]["can_review"]
    url += f"/{appeal['id']}"
    body = {"status": "reversed", "decision_note": "검토 후 복원"}
    assert auth_client.patch(url, json=body).status_code == 403
    for _ in range(2):
        assert reviewer.patch(url, json=body).status_code == 200
    assert reviewer.patch(url, json={**body, "status": "upheld"}).status_code == 409
    assert auth_client.get(f"/api/posts/{pid}").status_code == 200
    with Session(engine) as db:
        assert db.scalars(
            select(Action.reverts_action_id).where(Action.action_type == "restore")
        ).all() == [action["id"]]
