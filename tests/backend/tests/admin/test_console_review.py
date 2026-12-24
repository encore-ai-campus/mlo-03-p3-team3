from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from tests.helpers import set_user, signed_up
from tmi_admin.modules.accounts.models import User
from tmi_admin.modules.moderation.models import Report
from tmi_admin.modules.posts.models import Comment


def test_group_review(staff_client, other_client, new_client, engine):
    set_user(engine, "tester1", role="admin")
    signed_up(new_client(), "thirduser")
    post_id = other_client.post(
        "/api/posts", json={"title": "글제목", "content": "시험 본문"}
    ).json()["id"]
    with Session(engine) as db:
        ids = list(db.scalars(select(User.id).order_by(User.id)))
        comment = Comment(author_id=ids[1], post_id=post_id, content="가림 대상")
        db.add(comment)
        db.flush()
        cid = comment.id
        for reporter in (ids[0], ids[2]):
            db.add(
                Report(
                    reporter_id=reporter, target_type="comment", target_id=cid, reason_code="spam"
                )
            )
        db.commit()
    queue = staff_client.get("/api/admin/reports").json()["items"]
    assert queue and queue[0]["target_type"] == "comment"
    case = staff_client.post(f"/api/admin/reports/{queue[0]['id']}/review").json()
    assert len(case["reports"]) == 2 and "가림 대상" not in str(case)
    data = {
        "action_type": "hide",
        "target_type": "comment",
        "target_id": cid,
        "incident_id": case["id"],
        "reason": "도배",
    }
    assert (
        staff_client.post(
            "/api/admin/actions", json=data, headers={"Idempotency-Key": str(uuid4())}
        ).status_code
        == 201
    )
    with Session(engine) as db:
        assert db.get(Comment, cid).status == "hidden"
        assert set(db.scalars(select(Report.status))) == {"actioned"}
