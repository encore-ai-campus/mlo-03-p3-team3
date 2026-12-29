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
