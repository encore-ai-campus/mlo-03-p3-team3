from tests.helpers import set_user


def test_admin_permissions(admin_client, staff_client, engine):
    url = "/api/admin/access"
    assert admin_client.get(url).status_code == 401
    assert staff_client.get(url).status_code == 403
    for role in ("admin", "operator", "analyst"):
        set_user(engine, "tester1", role=role)
        data = staff_client.get(url).json()
        assert data["role"] == role
        assert ("users" in data["sections"]) == (role != "analyst")
        assert ("statistics" in data["sections"]) == (role != "operator")
    set_user(engine, "tester1", role="admin", status="suspended")
    assert staff_client.get(url).status_code == 403
