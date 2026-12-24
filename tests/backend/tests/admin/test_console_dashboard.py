from tests.helpers import set_user

URL = "/api/admin/dashboard"
PARAMS = {"from": "2026-12-01T15:00:00Z", "to": "2026-12-20T15:00:00Z", "granularity": "day"}


def test_dashboard(staff_client, engine):
    assert staff_client.get(URL, params=PARAMS).status_code == 403
    set_user(engine, "tester1", role="admin")
    assert staff_client.get(URL, params={**PARAMS, "to": PARAMS["from"]}).status_code == 422
    data = staff_client.get(URL, params=PARAMS).json()
    assert "recent" in data and len(data["series"]) == 19
    assert data["searches"] is None
    set_user(engine, "tester1", role="operator")
    assert "users" not in staff_client.get(URL, params=PARAMS).json()
    set_user(engine, "tester1", role="analyst")
    assert "recent" not in staff_client.get(URL, params=PARAMS).json()
