import pytest

from tmi_admin.tools.check_console import check_tables


def test_missing_analytics_tables():
    with pytest.raises(RuntimeError, match="activity_hourly"):
        check_tables(
            {
                "tmi": {
                    "users",
                    "posts",
                    "reports",
                    "admin_audit_logs",
                    "moderation_incidents",
                    "search_keywords",
                },
                "tmi_analytics": set(),
            }
        )


def test_legacy_volume_rejected():
    with pytest.raises(RuntimeError, match="tmi"):
        check_tables({"sns_dev": {"users", "posts"}})
