"""검색어 노출 심사는 검색 이력 조회 권한을 부여하지 않는다 (#452)."""

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from tests.helpers import set_user
from tmi_admin.modules.admin.models import AuditLog
from tmi_admin.modules.search.models import SearchKeyword

URL = "/api/admin/search-keywords"


@pytest.fixture
def reviewer(staff_client, engine):
    set_user(engine, "tester1", role="operator")
    return staff_client


def seed(engine, *terms):
    with Session(engine) as db:
        rows = [SearchKeyword(normalized=term) for term in terms]
        db.add_all(rows)
        db.commit()
        return [row.id for row in rows]


def change(row, status, **kwargs):
    return {
        "review_status": status,
        "expected_status": row["review_status"],
        "expected_reviewed_at": row["reviewed_at"],
        "reason": "공개 여부 검토",
        **kwargs,
    }


def test_review_permissions(admin_client, staff_client, engine):
    [key] = seed(engine, "비공개")
    for role, expected in [("member", 403), ("analyst", 403), ("operator", 200), ("admin", 200)]:
        set_user(engine, "tester1", role=role)
        assert staff_client.get(URL).status_code == expected
        if expected == 403:
            assert staff_client.patch(f"{URL}/{key}", json={}).status_code == 403
    assert admin_client.get(URL).status_code == 401
    assert admin_client.patch(f"{URL}/{key}", json={}).status_code == 401


def test_review_filters_order_and_cursor(reviewer, engine):
    first, second, _ = seed(engine, "커피%가게", "커피%거리", "커피콩")
    params = {"status": "pending", "q": "커피%", "limit": 1}
    page = reviewer.get(URL, params=params).json()
    assert [r["id"] for r in page["items"]] == [second]
    params["cursor"] = page["next_cursor"]
    last = reviewer.get(URL, params=params).json()
    assert [r["id"] for r in last["items"]] == [first] and last["next_cursor"] is None
    assert reviewer.get(URL, params={"cursor": "bad"}).status_code == 422
    assert reviewer.get(URL, params={"status": "unknown"}).status_code == 422


def test_review_audit_and_concurrent_decisions(reviewer, engine):
    [key] = seed(engine, "겨울캠핑")
    target = f"{URL}/{key}"
    [row] = reviewer.get(URL).json()["items"]
    approve = change(row, "approved")
    assert reviewer.patch(target, json=change(row, "pending")).status_code == 409
    assert reviewer.patch(target, json=approve).status_code == 200
    assert reviewer.patch(target, json=approve).status_code == 409
    assert reviewer.patch(target, json=change(row, "rejected")).status_code == 409
    [approved] = reviewer.get(URL, params={"status": "approved"}).json()["items"]
    assert approved["reviewed_at"] and approved["word"] == "겨울캠핑"
    assert reviewer.patch(target, json=change(approved, "excluded")).status_code == 200
    assert not reviewer.get(URL, params={"status": "approved"}).json()["items"]
    excluded = reviewer.get(URL).json()["items"][0]
    assert reviewer.patch(target, json=change(excluded, "pending")).status_code == 200
    assert reviewer.patch(target, json=approve).status_code == 409
    logs = reviewer.get("/api/admin/audit", params={"target_type": "search_keyword"}).json()
    assert [r["after_state"]["review_status"] for r in logs["items"]] == [
        "pending",
        "excluded",
        "approved",
    ]
    assert "겨울캠핑" not in str(logs)
    with Session(engine) as db:
        keyword = db.get(SearchKeyword, key)
        log = db.scalars(select(AuditLog).order_by(AuditLog.id)).first()
        assert log.target_id == key and log.actor_id == keyword.reviewed_by
        assert log.before_state == {"review_status": "pending"}
        assert log.reason == approve["reason"] and log.request_id


def test_review_validation(reviewer, engine):
    [key] = seed(engine, "여행")
    [row] = reviewer.get(URL).json()["items"]
    for patch in (
        {"reason": " "},
        {"reason": "가" * 501},
        {"reason": "보호 대상 hello@example.invalid"},
        {"reason": "hello＠example.invalid"},
        {"reason": "https：//example.invalid"},
        {"review_status": "held"},
        {"reviewed_by": 1},
        {"expected_reviewed_at": "yesterday"},
    ):
        payload = change(row, "rejected", **patch)
        assert reviewer.patch(f"{URL}/{key}", json=payload).status_code == 422
    assert reviewer.patch(f"{URL}/9999", json=change(row, "rejected")).status_code == 404


def test_contact_information_masked_and_cannot_be_approved(reviewer, engine):
    private = [
        "010-1234-5678",
        "010(1234)5678",
        "010 - 1234 - 5678",
        "010‐1234‐5678",
        "hello@example.invalid",
        "https://example.invalid",
    ]
    seed(engine, *private)
    rows = reviewer.get(URL).json()["items"]
    assert len(rows) == len(private) and not any(s in str(rows) for s in private)
    assert reviewer.get(URL, params={"q": "hello"}).json()["items"] == []
    assert reviewer.get(URL, params={"q": "010"}).json()["items"] == []
    assert reviewer.get(URL, params={"q": private[0]}).status_code == 422
    for row in rows:
        assert row["masked"] and "user_id" not in row
        target = f"{URL}/{row['id']}"
        assert reviewer.patch(target, json=change(row, "approved")).status_code == 422
        assert reviewer.patch(target, json=change(row, "excluded")).status_code == 200
