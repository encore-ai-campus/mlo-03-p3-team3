from datetime import UTC, datetime, timedelta

from tests.helpers import set_user
from tmi_admin.modules.analytics.window import period


def test_range_comparison():
    now = datetime(2026, 12, 18, tzinfo=UTC)
    p = period(now - timedelta(days=1), now, "previous", "hour")
    assert (p.end - p.start).days == 1 and p.previous_end == p.start
    assert p.start.tzinfo is None


def test_freshness(staff_client, engine):
    assert staff_client.get("/api/admin/freshness").status_code == 403
    set_user(engine, "tester1", role="admin")
    assert staff_client.get("/api/admin/freshness").json()["state"] == "missing"
