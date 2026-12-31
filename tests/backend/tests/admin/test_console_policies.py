from decimal import Decimal

from tests.helpers import set_user

URL = "/api/admin/policies"
RULE = dict(
    rule_code="M02",
    base_version=0,
    target="post",
    window_seconds=60,
    threshold=3,
    severity="high",
    active=True,
    reason="기준 추가",
    terms=["예시"],
)


def test_policy_history_and_permissions(staff_client, staff_other, engine):
    set_user(engine, "tester1", role="admin")
    set_user(engine, "tester2", role="operator")
    assert staff_other.get(URL).status_code == 403
    assert staff_other.post(URL, json=RULE).status_code == 403
    for bad in [dict(reason=" "), dict(target="user"), dict(terms=[]), dict(terms=["A", "a"])]:
        assert staff_client.post(URL, json={**RULE, **bad}).status_code == 422
    assert staff_client.post(URL, json=RULE).status_code == 201
    assert staff_client.post(URL, json=RULE).status_code == 409
    result = staff_client.post(URL, json={**RULE, "base_version": 1, "threshold": 7})
    assert result.json()["version"] == 2
    rules = staff_client.get(URL).json()["items"]
    assert rules[0]["active"] and not rules[1]["active"] and rules[1]["threshold"] == 3
    audit = "/api/admin/audit?target_type=policy"
    assert not staff_other.get(audit).json()["items"]
    assert staff_client.get(audit).json()["items"][0]["before_state"]["version"] == 1


def test_assign_role_and_revoke(staff_client, staff_other, engine):
    set_user(engine, "tester1", role="admin")
    url = "/api/admin/users/tester2/role"
    body = dict(expected="member", role="operator", reason="관제 배정")
    assert staff_other.patch(url, json=body).status_code == 403
    assert staff_client.patch(url.replace("tester2", "tester1"), json=body).status_code == 403
    assert staff_client.patch(url, json={**body, "role": "admin"}).status_code == 422
    assert staff_client.patch(url, json=body).status_code == 200
    assert staff_client.patch(url, json=body).status_code == 409
    assert staff_other.get("/api/admin/access").status_code == 401
    assert (
        staff_client.get("/api/admin/audit?action=role").json()["items"][0]["after_state"]
        == "operator"
    )


def test_search_policy_requires_admin_and_is_only_run_by_the_stream(
    admin_client, staff_client, engine
):
    policy = dict(RULE, rule_code="N04", target="user", terms=[], active=False)
    assert admin_client.get(URL).status_code == 401
    assert staff_client.post(URL, json=policy).status_code == 403
    set_user(engine, "tester1", role="admin")
    for bad in [
        dict(target="post"),
        dict(terms=["검색"]),
        dict(window_seconds=15),
        dict(threshold=1),
    ]:
        assert staff_client.post(URL, json=policy | bad).status_code == 422
    assert staff_client.post(URL, json=policy).status_code == 201
    assert staff_client.post(URL, json=policy).status_code == 409
    active = dict(policy, base_version=1, active=True, window_seconds=120, threshold=60)
    assert staff_client.post(URL, json=active).status_code == 201
    rows = staff_client.get(URL).json()["items"]
    assert [(row["rule_code"], row["version"], row["active"]) for row in rows] == [
        ("N04", 2, True),
        ("N04", 1, False),
    ]
    assert staff_client.post("/api/admin/detection/scans").json() == {"created": 0, "policies": 0}
    assert staff_client.get("/api/admin/incidents?source=anomaly_rule").json()["items"] == []


def test_ad_click_policy_is_a_daily_rate_and_its_counts_are_shown(staff_client, engine):
    from sqlalchemy.orm import Session

    from tmi_admin.modules.moderation.models import Incident

    set_user(engine, "tester1", role="admin")
    policy = dict(RULE, rule_code="N09", target="user", terms=[], threshold=50)
    assert staff_client.post(URL, json=policy | {"window_seconds": 3600}).status_code == 422
    policy["window_seconds"] = 86400
    assert staff_client.post(URL, json=policy | {"threshold": 101}).status_code == 422
    created = staff_client.post(URL, json=policy).json()
    assert staff_client.get(URL).json()["items"][0]["rule_code"] == "N09"
    assert staff_client.post("/api/admin/detection/scans").json()["policies"] == 0
    counts = {"date": "2026-12-31", "seen": 8, "spend": 500}
    with Session(engine) as db:
        db.add(
            Incident(
                policy_id=created["id"],
                source="anomaly_rule",
                target_type="user",
                target_id=1,
                hit_count=5,
                evidence=counts,
            )
        )
        db.commit()
    (item,) = staff_client.get("/api/admin/incidents?source=anomaly_rule").json()["items"]
    assert (item["rule"], item["count"], item["ads"]) == ("N09", 5, counts)


def test_search_queue_only_shows_counts_and_policy_window(staff_client, engine):
    from sqlalchemy.orm import Session

    from tmi_admin.modules.moderation.models import Incident

    set_user(engine, "tester1", role="admin")
    policy = dict(RULE, rule_code="N04", target="user", terms=[], threshold=30)
    created = staff_client.post(URL, json=policy).json()
    with Session(engine) as db:
        db.add(
            Incident(
                policy_id=created["id"],
                source="anomaly_rule",
                target_type="user",
                target_id=1,
                severity="high",
                observed_value=31,
                threshold_value=30,
                hit_count=31,
                evidence={"reason": "count", "internal": "비공개"},
            )
        )
        db.commit()
    set_user(engine, "tester1", role="operator")
    response = staff_client.get("/api/admin/incidents?source=anomaly_rule")
    (item,) = response.json()["items"]
    assert (item["rule"], item["version"], item["window_seconds"]) == ("N04", 1, 60)
    assert (item["status"], Decimal(item["observed"]), Decimal(item["threshold"])) == (
        "open",
        31,
        30,
    )
    assert "비공개" not in response.text
