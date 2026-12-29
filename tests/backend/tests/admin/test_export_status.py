"""검색 화면에서 유보한 비교와 검사 상태가 내려받기에서 사라지지 않는다."""

import csv
from datetime import date, datetime
from io import BytesIO, StringIO

from openpyxl import load_workbook

from tests.admin.test_search_freshness import source  # noqa: F401
from tests.admin.test_search_period import CSV, URL, add, quality  # noqa: F401
from tmi_admin.modules.analytics import quality_alert

PARAMS = {"from": "2026-12-29T06:00:00Z", "to": "2026-12-29T08:00:00Z"}


def test_partial_period_and_warning_survive_export(staff_client, add, quality, source, monkeypatch):  # noqa: F811
    add("2026-12-29 07:00", 10)
    quality(7, 10, 2, 5, 4, 1)
    for name in ("search_hourly", "search_quality_hourly"):
        source[name] = [
            dict(
                bucket_start=datetime(2026, 12, 29, 7),
                pending=0,
                computed_at=datetime(2026, 12, 29, 8),
            )
        ]
    source["pipeline_runs"] = [
        dict(
            job="usage_daily",
            partition_dt=date(2026, 12, 29),
            ended_at=datetime(2026, 12, 29, 23),
            status="success",
        )
    ]
    rows = [
        dict(
            check_id="DQ-S14",
            partition_dt=date(2026, 12, 29),
            status="fail",
            run_at=datetime(2026, 12, 29, 9),
            affects_metrics="searches",
        )
    ]
    monkeypatch.setattr(quality_alert, "analytics", lambda *a, **kw: rows)
    current = staff_client.get(URL, params=PARAMS).json()
    assert current["items"][0]["quality_state"] == "partial"
    assert current["quality_checks"] == "fail"
    snapshot = staff_client.get("/api/admin/freshness/search", params=PARAMS).json()["jobs"]
    for name in ("volume", "quality"):
        assert not snapshot[name]["comparable"] and snapshot[name]["state"] == "partial"
    legacy = staff_client.get(CSV, params=PARAMS)
    assert len(legacy.content.decode("utf-8-sig").splitlines()[0].split(",")) == 5
    response = staff_client.get(CSV, params=PARAMS | {"format": "csv"})
    (row,) = csv.DictReader(StringIO(response.content.decode("utf-8-sig")))
    xlsx = staff_client.get(CSV, params=PARAMS | {"format": "xlsx"})
    sheet = load_workbook(BytesIO(xlsx.content)).active
    header, record = sheet.values
    excel = dict(zip(header, record, strict=True))
    for result in (row, excel):
        assert result["검색량 집계"] == result["품질 집계"] == "일부 집계"
        assert result["검색량 비교"] == "확정 비교 보류"
        assert result["품질 검사"] == "품질 경고"
        assert result["경고 대상"] == "2026-12-29 검색 품질"
        assert int(result["클릭"]) == 5
        assert "커피" not in str(result)
    rows[0]["status"] = "pass"
    data = staff_client.get(CSV, params=PARAMS | {"format": "csv"})
    (clean,) = csv.DictReader(StringIO(data.content.decode("utf-8-sig")))
    assert clean["경고 대상"] == "" and clean["품질 검사"] == "일부 검사 미실행"
