from tests.helpers import set_user

URL = "/api/admin/content"
PARAMS = {"from": "2026-12-01T15:00:00Z", "to": "2026-12-20T15:00:00Z", "granularity": "day"}


def test_content(staff_client, engine):
    assert staff_client.get(URL, params=PARAMS).status_code == 403
    set_user(engine, "tester1", role="admin")
    assert staff_client.get(URL, params={**PARAMS, "to": PARAMS["from"]}).status_code == 422
    data = staff_client.get(URL, params=PARAMS).json()
    assert data["posts"]["value"] == 0 and data["types"] == []
    assert all(row["value"] == 0 for row in data["responses"])
    set_user(engine, "tester1", role="operator")
    assert staff_client.get(URL, params=PARAMS).status_code == 403
