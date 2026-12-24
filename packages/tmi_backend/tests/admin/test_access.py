from tests.helpers import set_user


def test_admin_permissions(client, auth_client, engine):
    url = "/api/admin/access"
    assert client.get(url).status_code == 401
    assert auth_client.get(url).status_code == 403
    for role in ("admin", "operator", "analyst"):
        set_user(engine, "tester1", role=role)
        data = auth_client.get(url).json()
        assert data["role"] == role
        assert ("users" in data["sections"]) == (role != "analyst")
        assert ("statistics" in data["sections"]) == (role != "operator")
    set_user(engine, "tester1", role="admin", status="suspended")
    assert auth_client.get(url).status_code == 403
