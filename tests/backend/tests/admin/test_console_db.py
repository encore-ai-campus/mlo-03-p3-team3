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
                    "search_keywords",
                },
                "tmi_ads": {"advertisers", "ad_campaigns", "ad_creatives"},
                "tmi_admin": {"admin_audit_logs", "moderation_incidents"},
                "tmi_analytics": set(),
            }
        )


def test_legacy_volume_rejected():
    with pytest.raises(RuntimeError, match="tmi"):
        check_tables({"sns_dev": {"users", "posts"}})
