from uuid import uuid4

from sqlalchemy import update
from sqlalchemy.orm import Session

from app.modules.posts.models import Post
from tests.helpers import set_user


def test_counts_are_scoped_and_changed_target_is_protected(auth_client, other_client, engine):
    url = "/api/admin/queue-counts"
    assert auth_client.get(url).status_code == 403
    set_user(engine, "tester1", role="analyst")
    assert auth_client.get(url).status_code == 403
    set_user(engine, "tester1", role="admin")
    pid = other_client.post(
        "/api/posts", json={"title": "제목", "content": "주의 링크 https://example.org"}
    ).json()["id"]
    body = dict(
        rule_code="M03",
        base_version=0,
        target="post",
        window_seconds=60,
        threshold=1,
        severity="critical",
        active=True,
        reason="링크 검토",
    )
    assert auth_client.post("/api/admin/policies", json=body).status_code == 201
    assert auth_client.post("/api/admin/detection/scans").json()["created"] == 1
    set_user(engine, "tester1", role="operator")
    assert auth_client.get(url).json() == dict(posts=1, reports=0, appeals=0, anomaly=0)
    ident = auth_client.get("/api/admin/incidents").json()["items"][0]["id"]
    path = f"/api/admin/incidents/{ident}"
    assert (
        auth_client.patch(path, json={"assignee": "me", "status": "in_review"}).status_code == 200
    )
    with Session(engine) as db:
        db.execute(
            update(Post).where(Post.id == pid).values(content="수정 후", version=Post.version + 1)
        )
        db.commit()
    detail = auth_client.get(path + "?reveal=true")
    assert detail.json()["changed"] and "수정 후" not in detail.text
    for action in ["hide", "warn", "dismiss"]:
        dismiss = action == "dismiss"
        response = auth_client.post(
            "/api/admin/actions",
            headers={"Idempotency-Key": str(uuid4())},
            json={
                "action_type": action,
                "target_type": "incident" if dismiss else "post",
                "target_id": ident if dismiss else pid,
                "incident_id": ident,
                "reason": "변경 확인",
            },
        )
        assert response.status_code == (201 if dismiss else 409)
    assert auth_client.get(url).json()["posts"] == 0
    assert other_client.get(f"/api/posts/{pid}").status_code == 200
