from datetime import date, datetime, timedelta

from sqlalchemy.exc import OperationalError

from tmi_admin.modules.analytics import quality_alert as dq
from tmi_admin.modules.analytics.window import period

DAY = date(2026, 12, 28)
W = period(
    datetime.fromisoformat("2026-12-28T23:00:00+09:00"),
    datetime.fromisoformat("2026-12-29T00:00:00+09:00"),
    compare="week_ago",
)


def row(check, day=DAY, status="fail", affects="searches"):
    return dict(
        partition_dt=day,
        check_id=check,
        status=status,
        run_at=datetime(2026, 12, 29),
        affects_metrics=affects,
        private="검색어 원문",
    )


def test_only_related_dates_and_metrics_are_warned(monkeypatch):
    rows = [
        row("DQ-S14"),
        row("DQ-U08", DAY - timedelta(days=1)),
        row("DQ-S08"),
        row("DQ-R05", DAY - timedelta(days=7)),
        row("DQ-S13", affects="views"),
        row("DQ-R07", DAY - timedelta(days=7)),
    ]
    monkeypatch.setattr(dq, "analytics", lambda *args, **kw: rows)
    response = dq.summary(None, W)
    assert "검색어 원문" not in str(response)
    assert response["quality_checks"] == "fail"
    warning = response["quality_warning"]
    assert [(x["day"], x["metrics"]) for x in warning["affected"]] == [
        ("2026-12-28", ["quality"]),
        ("2026-12-21", ["comparison"]),
    ]
    rows.clear()
    assert dq.summary(None, W)["quality_checks"] == "unchecked"
    rows.extend(row(rule, status="pass") for rule in dq.RULES)
    assert dq.summary(None, W)["quality_checks"] == "partial"
    rows.extend(
        row(rule, DAY - timedelta(days=7), "pass")
        for rule, metrics in dq.RULES.items()
        if "volume" in metrics
    )
    assert dq.summary(None, W) == {"quality_checks": "pass", "quality_warning": None}
    rows[0]["status"] = "error"
    assert dq.summary(None, W)["quality_checks"] == "error"


def test_analytics_error_does_not_suppress_ranking(monkeypatch):
    def broken(*args, **kwargs):
        raise OperationalError("", {}, Exception("원문"))

    monkeypatch.setattr(dq, "analytics", broken)
    assert dq.summary(None, W) == {"quality_checks": "error", "quality_warning": None}
