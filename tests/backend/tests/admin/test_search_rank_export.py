"""반복 검색을 제거한 순위와 원래의 검색 품질 분모를 동시에 검증한다."""

import csv
from datetime import datetime
from io import BytesIO, StringIO

from openpyxl import load_workbook

from tests.admin.test_search_period import CSV, HOUR, URL, add, quality  # noqa: F401
from tmi_admin.modules.analytics import search_rank_source


def test_rank_quality_counts(staff_client, add, quality, monkeypatch):  # noqa: F811
    add("2026-12-29 07:00", 40)
    quality(7, 40, 10, 21, 15, 3)

    def read(db, start, end):
        marker = dict(
            bucket_start=start,
            keyword_id=0,
            word=None,
            searches=0,
            unique_searchers=0,
            is_provisional=start == datetime(2026, 12, 29, 7),
        )
        return [
            marker,
            marker
            | dict(
                keyword_id=1, word="커피", searches=20 if start.hour == 7 else 8, unique_searchers=6
            ),
        ]

    monkeypatch.setattr(search_rank_source, "read", read)
    (row,) = staff_client.get(URL, params=HOUR).json()["items"]
    assert row["volume"] == 20 and row["quality_searches"] == 40 and row["raw_volume"] == 40
    assert row["click_rate"] == 50 and row["reaction_rate"] == 20
    res = staff_client.get(CSV, params=HOUR | {"format": "csv"})
    (record,) = csv.DictReader(StringIO(res.content.decode("utf-8-sig")))
    xlsx = staff_client.get(CSV, params=HOUR | {"format": "xlsx"})
    header, values = load_workbook(BytesIO(xlsx.content)).active.values
    for export in (record, dict(zip(header, values, strict=True))):
        assert export["순위 집계"] == "잠정" and export["비교 기간 순위 집계"] == "확정"
        assert export["순위 비교"] == "기준 부족"
        assert int(export["검색 수"]) == 20 and int(export["품질 검색 수"]) == 40
        assert int(export["시간당 최대 고유 인원"]) == 6 and "커피" not in str(export)


def test_schema_installed_before_first_run(staff_client, add, engine, monkeypatch):  # noqa: F811
    from tmi_admin.modules.analytics.models import SearchRankHourly

    add("2026-12-29 07:00", 40)
    report = staff_client.get(URL, params=HOUR).json()
    assert report["ranking_state"] == "uninitialized" and report["items"][0]["volume"] == 40
    csvfile = staff_client.get(CSV, params=HOUR | {"format": "csv"})
    (row,) = csv.DictReader(StringIO(csvfile.content.decode("utf-8-sig")))
    assert row["순위 집계"] == "가동 전 · 기존 검색량"
    with engine.begin() as db:
        db.execute(
            SearchRankHourly.__table__.insert(),
            dict(
                bucket_start=datetime(2026, 12, 24, 7),
                keyword_id=0,
                searches=0,
                unique_searchers=0,
                computed_at=datetime(2026, 12, 29, 7),
                is_provisional=False,
            ),
        )
    report = staff_client.get(URL, params=HOUR).json()
    assert report["ranking_state"] == "missing" and not report["items"]
    monkeypatch.setattr(search_rank_source, "read", lambda *args: None)
    report = staff_client.get(URL, params=HOUR).json()
    assert report["ranking_state"] == "legacy" and report["items"][0]["volume"] == 40
