from datetime import date, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from tests.helpers import set_user
from tmi_admin.db.base import utcnow
from tmi_admin.modules.admin.models import AuditLog
from tmi_admin.modules.search.models import SearchKeyword
from tmi_admin.modules.trends.models import TrendTopic

DAY = date(2025, 3, 7)
URL = "/api/admin/trends"
GAPS = f"{URL}/gaps?day={DAY}"
TOPICS = f"{URL}/topics?day={DAY}"


def seed(engine):
    with Session(engine) as db:
        for key, (word, state) in enumerate(
            [
                ("연말정산", "available"),
                ("산행", "empty"),
                ("기타", "missing"),
                ("초콜릿", "protected"),
                ("010(1234)5678", "empty"),
                ("숨김", "empty"),
            ],
            1,
        ):
            db.add(
                SearchKeyword(
                    id=key, normalized=word, review_status="approved" if key != 6 else "excluded"
                )
            )
            db.add(
                TrendTopic(
                    id=key,
                    label=word,
                    period="day",
                    period_start=DAY,
                    computed_at=datetime(2025, 3, 8),
                    keywords={
                        "source": "keyword_gap_daily",
                        "active": 1,
                        "keyword_id": key,
                        "search_count": 30,
                        "post_count": 5 if key == 1 else 0,
                        "content_state": state,
                        "growth_rate": "0.25",
                        **({"growth_verified": True} if key == 1 else {}),
                        "zero_rate": "0.2",
                    },
                    search_to_post_ratio=6 if key == 1 else None,
                    score={1: 6, 2: 30}.get(key, 0),
                )
            )
        db.commit()


def payload(row, status="approved"):
    return {
        "expected_status": row["review_status"],
        "expected_reviewed_at": row["reviewed_at"],
        "expected_computed_at": row["computed_at"],
        "review_status": status,
        "reason": "글감 검토",
    }


def test_gap_list_permissions_and_privacy(staff_client, admin_client, engine):
    seed(engine)
    assert admin_client.get(GAPS).status_code == 401
    assert staff_client.get(GAPS).status_code == 403
    set_user(engine, "tester1", role="analyst")
    items = staff_client.get(GAPS).json()["items"]
    assert [row["id"] for row in items] == [2, 1, 3, 4]
    empty, row, missing, protected = items
    assert row["searches"] == 30 and row["posts"] == 5 and row["search_to_post_ratio"] == 6
    assert row["zero_rate"] == 0.2 and row["growth_rate"] == 0.25
    assert empty["growth_rate"] is None  # 과거에 저장한 미검증 증가율은 숨긴다.
    assert "growth_verified" not in row
    assert "keywords" not in row and "reviewed_by" not in row
    assert empty["posts"] == 0 and empty["search_to_post_ratio"] is None
    for item in (missing, protected):
        assert item["posts"] is None and item["search_to_post_ratio"] is None
    assert staff_client.patch(f"{URL}/topics/1", json=payload(row)).status_code == 403
    assert staff_client.get(GAPS + "&limit=1").json()["items"] == [empty]
    assert staff_client.get(GAPS + "&limit=101").status_code == 422
    assert staff_client.get(f"{URL}/gaps?day=2099-01-01").status_code == 422
    set_user(engine, "tester1", role="operator")
    assert staff_client.get(GAPS).status_code == 403
    assert "searches" not in staff_client.get(TOPICS).json()["items"][0]


def test_review_lock_eligibility_and_audit(staff_client, engine):
    seed(engine)
    set_user(engine, "tester1", role="operator")
    items = staff_client.get(TOPICS).json()["items"]
    target = f"{URL}/topics/1"
    old = payload(items[1])
    for item in items[2:]:
        assert (
            staff_client.patch(f"{URL}/topics/{item['id']}", json=payload(item)).status_code == 422
        )
    for key in (5, 6):
        assert staff_client.patch(f"{URL}/topics/{key}", json=old).status_code == 404
    for invalid in ({"reason": "010-1234-5678"}, {"reason": " "}, {"review_status": "rejected"}):
        assert staff_client.patch(target, json=old | invalid).status_code == 422
    approved = staff_client.patch(target, json=old).json()
    assert approved["review_status"] == "approved"
    assert staff_client.patch(target, json=old).status_code == 409
    set_user(engine, "tester1", role="admin")
    held = staff_client.patch(target, json=payload(approved, "held")).json()
    assert held["review_status"] == "held"
    with Session(engine) as db:
        audit = db.scalars(select(AuditLog).where(AuditLog.action == "topic.review")).all()
        assert len(audit) == 2 and audit[1].before_state == {"review_status": "approved"}
        assert audit[1].after_state == {"review_status": "held"} and audit[1].reason == "글감 검토"
        assert db.get(SearchKeyword, 1).review_status == "approved"
        db.get(TrendTopic, 1).computed_at = utcnow() - timedelta(hours=1)
        db.commit()
    assert staff_client.patch(target, json=payload(held)).status_code == 409
    with Session(engine) as db:
        db.get(SearchKeyword, 1).review_status = "excluded"
        db.commit()
    assert staff_client.patch(target, json=payload(held)).status_code == 404
    assert "연말정산" not in staff_client.get(GAPS).text
