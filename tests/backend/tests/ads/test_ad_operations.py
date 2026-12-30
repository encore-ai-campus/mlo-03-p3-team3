"""광고 관제 읽기 경로. 로컬 Parquet와 테스트 DB만 사용한다."""

from datetime import date

import duckdb
import pytest
from sqlalchemy import update
from sqlalchemy.orm import Session

from tests.ads.test_self_serve import (  # noqa: F401
    BASE,
    SITE,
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
from tmi_admin.modules.ads.admin import health, mart
from tmi_advertiser.modules.ads import insights
from tmi_sns.modules.ads.models import AdAccount

DAY = date(2026, 12, 29)
WINDOW = {"from": "2026-12-28T15:00:00Z", "to": "2026-12-29T15:00:00Z"}


def parquet(root, table, sql):
    folder = root / table / f"dt={DAY}"
    folder.mkdir(parents=True)
    path = folder / "part-test.parquet"
    with duckdb.connect() as conn:
        conn.execute(f"COPY ({sql}) TO ? (FORMAT PARQUET)", [str(path)])
    (folder / "_SUCCESS").touch()
    return path


@pytest.fixture
def files(tmp_path, monkeypatch):
    for app in (mart, insights):
        monkeypatch.setattr(app.settings, "ad_mart_root", str(tmp_path))
    return tmp_path


def test_mart_view(files, boss, operator):  # noqa: F811
    url = BASE + "/ads/reports/mart"
    assert operator.get(url, params=WINDOW).status_code == 403
    assert boss.get(url, params=WINDOW).json()["state"] == "missing"
    path = parquet(
        files,
        "fact_ad_impression",
        """
        SELECT 5 AS advertiser_id, 1 AS campaign_id, 3 AS ad_group_id,
        i%2 AS creative_id, 44 AS user_id, true AS is_exposed, i+1 AS user_day_nth,
        true AS is_viewable, i<10 AS is_valid_click, (i<10)::INT AS click_count,
        NULL::VARCHAR AS invalid_reason, IF(i<10,100,0) AS charged_amount,
        i=1 AS is_converted, true AS is_conversion_final, i=2 AS is_hidden,
        false AS is_recovered, IF(i<15,'interest','general') AS match_reason,
        CASE WHEN i=21 THEN NULL ELSE i=20 END AS is_virtual FROM range(22) t(i)""",
    )
    data = boss.get(url, params=WINDOW | {"level": "creative"}).json()
    assert data["state"] == "ready" and len(data["rows"]) == 2
    total = data["total"]
    assert total["served"] == 20 and total["reach"] == 1 and total["review_count"] == 1
    assert total["frequency"] == 20 and total["ctr"] == 50 and total["cvr"] == 10
    assert total["match_rate"] == 75 and total["hide_rate"] == 5 and total["cpa"] == 1000
    assert total["final"] and "user_id" not in str(data)
    for audience in ("unknown", "virtual"):
        assert mart.read(DAY, DAY, "group", audience)["total"]["served"] == 1
    partial = mart.read(DAY, date(2026, 12, 30), "advertiser", "real")
    assert partial["state"] == "partial" and not partial["total"]["final"]
    path.write_bytes(b"incomplete")
    assert mart.read(DAY, DAY, "campaign", "real")["state"] == "unavailable"


def test_only_own_real_creatives(files, site, advertiser):  # noqa: F811
    parquet(
        files,
        "ad_daily",
        f"""
        SELECT * FROM (VALUES
        ({advertiser},17,false,100,90,60,4,1,2,true,400),
        ({advertiser},17,true,100,90,60,4,1,2,true,400),
        ({advertiser},18,NULL,100,90,60,4,1,2,true,400),
        ({advertiser + 1},19,false,100,90,60,4,1,2,true,400))
        t(advertiser_id,creative_id,is_virtual,served,exposed,viewable,clicks,hides,
        conversions,is_conversion_final,spend)""",
    )
    parquet(
        files,
        "ad_fatigue_daily",
        """
        SELECT * FROM (VALUES (17,false,1,50,40),(17,false,4,50,20),(17,true,5,100,100))
        t(creative_id,is_virtual,nth,exposed,viewable)""",
    )
    params = {"from": str(DAY), "to": "2026-12-30", "advertiser_id": advertiser + 1}
    data = site.get(SITE + "/reports/insights", params=params).json()
    assert data["state"] == "ready"
    (row,) = data["items"]
    assert row["creative_id"] == 17 and row["cvr"] == 50 and row["cpa"] == 200
    assert row["fatigue"] == {"drop_pct": 50, "review": True}
    assert insights.read(advertiser + 2, DAY, DAY)["items"] == []
    assert insights._advice({1: (50, 40), 4: (50, 28)})["review"] is False
    assert insights._advice({1: (49, 40), 4: (50, 10)}) is None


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
