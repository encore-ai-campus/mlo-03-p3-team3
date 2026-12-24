from tests.helpers import set_user


def test_role_specific_metrics(client, auth_client, engine):
    url = "/api/admin/overview"
    assert client.get(url).status_code == 401
    assert auth_client.get(url).status_code == 403
    set_user(engine, "tester1", role="admin")
    summary = auth_client.get(url).json()
    assert summary["metrics"] == {"users": 1, "joined": 1, "posts": 0, "pending": 0}
    assert summary["recent"] == []
    set_user(engine, "tester1", role="operator")
    assert auth_client.get(url).json()["metrics"] == {"pending": 0}
    set_user(engine, "tester1", role="analyst")
    summary = auth_client.get(url).json()
    assert "recent" not in summary
    assert "pending" not in summary["metrics"]
