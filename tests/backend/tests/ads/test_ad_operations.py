"""광고 관제 읽기 경로. 테스트 DB만 사용한다."""

from datetime import date

from sqlalchemy import update
from sqlalchemy.orm import Session

from tests.ads.test_self_serve import (  # noqa: F401
    BASE,
    ads_on,
    advertiser,
    boss,
    brand,
    live,
    made,
    manager,
    operator,
    site,
)
from tmi_admin.modules.ads.admin import health
from tmi_sns.modules.ads.models import AdAccount

DAY = date(2026, 12, 29)
WINDOW = {"from": "2026-12-28T15:00:00Z", "to": "2026-12-29T15:00:00Z"}


def test_review_context(operator, manager, made):  # noqa: F811
    url = f"{BASE}/ad-creatives/{made[2]}/related-reports"
    assert operator.get(url).json() == {"account": 0, "post": None}
    assert manager.get(url).status_code == 403


def test_billing_gap_and_delivery(boss, live, engine):  # noqa: F811
    url = BASE + "/ads/billing/summary"
    assert boss.get(url).json()["mismatches"] == 0
    with Session(engine) as db:
        db.execute(update(AdAccount).values(balance=50))
        db.commit()
    summary = boss.get(url).json()
    assert summary["absolute_gap"] == 9950 and summary["mismatches"] == 1
    detail = boss.get(f"{BASE}/ad-campaigns/{live[0]}").json()
    assert "광고주 잔액 부족" in detail["delivery_reasons"] and detail["low_balance"]


def test_last_attempt_and_missing(monkeypatch, boss):  # noqa: F811
    runs = [
        {"job": "ad_mart", "status": status, "partition_dt": DAY}
        for status in ("failed", "success")
    ]
    monkeypatch.setattr(
        health, "analytics", lambda db, sql, **kw: runs if "pipeline_runs" in sql else []
    )
    result = boss.get(BASE + "/ads/health", params=WINDOW).json()
    assert [job["days"][0]["status"] for job in result["jobs"]] == ["missing", "failed"]
    assert all(check["status"] == "missing" for check in result["checks"])
