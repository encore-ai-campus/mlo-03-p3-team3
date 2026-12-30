"""이전 시간대의 소수 검색자를 순위와 다운로드에서 보호한다."""

import csv
from io import BytesIO, StringIO

import pytest
from openpyxl import load_workbook
from sqlalchemy import text

from tests.admin.test_search_period import CSV, HOUR, URL, add  # noqa: F401


@pytest.mark.parametrize("people", [1, 4, 5])
def test_protected_comparison_never_means_zero(staff_client, add, engine, people):  # noqa: F811
    add("2026-12-29 06:00", 10)
    add("2026-12-29 07:00", 17)
    with engine.begin() as db:
        db.execute(
            text("""UPDATE tmi_admin.search_hourly SET unique_searchers=:people
                    WHERE searches=10"""),
            {"people": people},
        )
    public = people >= 5
    (row,) = staff_client.get(URL, params=HOUR).json()["items"]
    assert row["comparison_state"] == ("available" if public else "protected")
    assert row["before"] == (10 if public else None)
    assert row["growth"] == (70 if public else None)
    assert row["rising"] is public
    for fmt in ({}, {"format": "csv"}):
        response = staff_client.get(CSV, params=HOUR | fmt)
        header, record = csv.reader(StringIO(response.content.decode("utf-8-sig")))
        assert record[2] == ("10" if public else "")
        if fmt:
            assert record[header.index("증가율")] == ("70.0%" if public else "")
    xlsx = staff_client.get(CSV, params=HOUR | {"format": "xlsx"})
    sheet = load_workbook(BytesIO(xlsx.content)).active
    assert sheet["C2"].value == row["before"]
    assert sheet["Q2"].value == (0.7 if public else None)
    for tab in ("rising", "new"):
        data = staff_client.get(CSV, params=HOUR | {"ranking": tab})
        assert len(data.content.decode("utf-8-sig").splitlines()) == 1 + int(
            tab == "rising" and public
        )


def test_comparison_never_sums_hourly_unique_counts(staff_client, add, engine):  # noqa: F811
    params = {"from": "2026-12-29T06:00:00Z", "to": "2026-12-29T08:00:00Z"}
    for hour in range(4, 8):
        add(f"2026-12-29 {hour:02d}:00", 10 if hour < 6 else 20)
    with engine.begin() as db:
        db.execute(text("UPDATE tmi_admin.search_hourly SET unique_searchers=3 WHERE searches=10"))
    (row,) = staff_client.get(URL, params=params).json()["items"]
    assert row["comparison_state"] == "protected"
    assert row["before"] is row["growth"] is None and not row["rising"]
