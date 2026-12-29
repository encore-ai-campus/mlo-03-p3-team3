from tests.helpers import set_user

URL = "/api/admin/members"
PARAMS = {"from": "2026-12-01T15:00:00Z", "to": "2026-12-20T15:00:00Z", "granularity": "day"}


def test_members(staff_client, engine):
    assert staff_client.get(URL, params=PARAMS).status_code == 403
    set_user(engine, "tester1", role="admin")
    assert staff_client.get(URL, params={**PARAMS, "to": PARAMS["from"]}).status_code == 422
    data = staff_client.get(URL, params=PARAMS).json()
    assert data["total"] == 1 and data["latest"] == {}
    assert len(data["heat"]) == 7


def test_activity_zero():
    from datetime import datetime

    from tmi_admin.modules.analytics.members import activity

    result = activity(
        [dict(metric="active_users", value=0, bucket_start=datetime(2026, 12, 20, 15))]
    )
    assert result["heat"][0][0] == 0 and result["heat"][0][1] is None
