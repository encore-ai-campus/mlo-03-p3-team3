from datetime import datetime

from tests.helpers import set_user


def test_kst_statistics(staff_client, engine):
    url = "/api/admin/stats/joins?days=7"
    assert staff_client.get(url).status_code == 403
    set_user(engine, "tester1", role="analyst")
    from unittest.mock import patch

    from tmi_admin.modules.analytics import service

    with patch.object(service, "utcnow", return_value=datetime(2026, 12, 18, 16)):
        set_user(engine, "tester1", created_at=datetime(2026, 12, 18, 15))
        series = staff_client.get(url).json()["series"]
        assert len(series) == 7
        assert series[-1] == {"day": "2026-12-19", "value": 1}
        assert all(point["value"] == 0 for point in series[:-1])
    assert staff_client.get("/api/admin/stats/posts?days=0").status_code == 422
    assert staff_client.get("/api/admin/stats/unknown").status_code == 422
    set_user(engine, "tester1", role="operator")
    assert staff_client.get(url).status_code == 403
