from tests.helpers import set_user


def test_role_specific_metrics(admin_client, staff_client, engine):
    url = "/api/admin/overview"
    assert admin_client.get(url).status_code == 401
    assert staff_client.get(url).status_code == 403
    set_user(engine, "tester1", role="admin")
    summary = staff_client.get(url).json()
    assert summary["metrics"] == {"users": 1, "joined": 1, "posts": 0, "pending": 0}
    assert summary["recent"] == []
    set_user(engine, "tester1", role="operator")
    assert staff_client.get(url).json()["metrics"] == {"pending": 0}
    set_user(engine, "tester1", role="analyst")
    summary = staff_client.get(url).json()
    assert "recent" not in summary
    assert "pending" not in summary["metrics"]
