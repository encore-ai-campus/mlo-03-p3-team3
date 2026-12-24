from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.accounts.models import User
from app.modules.moderation.models import DetectionPolicy
from tests.helpers import set_user


def test_rule_hit_and_privacy(auth_client, other_client, engine):
    set_user(engine, "tester1", role="admin")
    other_client.post("/api/posts", json={"title": "예시", "content": "검토후보"})
    with Session(engine) as db:
        actor = db.scalar(select(User.id))
        for code in ["M02", "N02"]:
            db.add(
                DetectionPolicy(
                    rule_code=code,
                    version=1,
                    threshold=1,
                    target="post",
                    config={"terms": ["검토후보"]},
                    is_active=True,
                    created_by=actor,
                    window_seconds=86400,
                    severity="high",
                )
            )
        db.commit()
    scan = "/api/admin/detection/scans"
    assert other_client.post(scan).status_code == 403
    assert auth_client.post(scan).json()["created"] == 2
    assert auth_client.post(scan).json()["created"] == 0
    queue = "/api/admin/incidents?severity=high&assignee=none&source=content_rule"
    result = auth_client.get(queue)
    assert len(result.json()["items"]) == 1 and "검토후보" not in result.text
    assert (
        auth_client.get("/api/admin/incidents?source=anomaly_rule").json()["items"][0][
            "target_type"
        ]
        == "user"
    )
    assert other_client.get("/api/admin/incidents").status_code == 403
