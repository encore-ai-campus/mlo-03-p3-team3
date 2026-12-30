"""화면과 같은 검색 기간·상위 목록·품질 값을 내려받는다."""

import csv
from datetime import datetime
from io import BytesIO, StringIO

from openpyxl import load_workbook
from sqlalchemy import text

from tests.admin.test_search_period import CSV, HOUR, add, quality  # noqa: F401
from tests.helpers import set_user


def read_csv(res):
    assert res.status_code == 200
    return list(csv.reader(StringIO(res.content.decode("utf-8-sig"))))


def test_search_export_formats(staff_client, add, quality, engine):  # noqa: F811
    add("2026-12-29 07:00", 10)
    quality(7, 10, 2, 5, 4, 1)
    with engine.begin() as db:
        db.execute(text("UPDATE search_keywords SET normalized='=1+커피' WHERE id=1"))
    legacy = read_csv(staff_client.get(CSV, params=HOUR))
    assert legacy[1] == ["1", "10", "", "0", "5"]
    res = staff_client.get(CSV, params=HOUR | {"format": "csv"})
    header, row = read_csv(res)
    assert "커피" not in res.text
    assert row[:5] == ["1", "10", "", "0", "5"]
    assert row[5:9] == ["20.0%", "50.0%", "25.0%", "확정"]
    assert row[9:11] == ["2026-12-29 16:00", "2026-12-29 17:00"]
    xlsx = staff_client.get(CSV, params=HOUR | {"format": "xlsx"})
    assert xlsx.headers["cache-control"] == "no-store"
    assert "spreadsheetml" in xlsx.headers["content-type"]
    sheet = load_workbook(BytesIO(xlsx.content)).active
    assert [cell.value for cell in sheet[1]] == header
    assert sheet["E2"].value == 5
    assert sheet["G2"].value == 0.5 and sheet["G2"].number_format == "0.0%"
    assert sheet["J2"].value == datetime(2026, 12, 29, 16)
    assert all(c.data_type != "f" and "커피" not in str(c.value) for c in sheet[2])
    with engine.begin() as db:
        db.execute(text("UPDATE search_keywords SET review_status='excluded' WHERE id=1"))
    assert len(read_csv(staff_client.get(CSV, params=HOUR | {"format": "csv"}))) == 1
    assert (
        load_workbook(
            BytesIO(staff_client.get(CSV, params=HOUR | {"format": "xlsx"}).content)
        ).active.max_row
        == 1
    )


def test_search_export_selected_ranking_and_missing(staff_client, add, quality, engine):  # noqa: F811
    for key, before, volume in [(1, 20, 30), (2, 10, 25)]:
        add("2026-12-29 06:00", before, key)
        add("2026-12-29 07:00", volume, key)
    quality(7, 30, 0, 0, 0, 0, provisional=1)
    params = HOUR | {"format": "csv", "ranking": "rising"}
    _, faster, slower = read_csv(staff_client.get(CSV, params=params))
    assert faster[1] == "25" and faster[4] == "" and faster[8] == "미집계"
    assert slower[4:9] == ["0", "0.0%", "0.0%", "", "잠정"]
    assert len(read_csv(staff_client.get(CSV, params=params | {"ranking": "new"}))) == 1
    with engine.begin() as db:
        db.execute(text("UPDATE tmi_admin.search_hourly SET unique_searchers=4 WHERE keyword_id=1"))
    assert len(read_csv(staff_client.get(CSV, params=params))) == 2
    for bad in [{"ranking": "all"}, {"format": "pdf"}]:
        assert staff_client.get(CSV, params=params | bad).status_code == 422
    set_user(engine, "tester1", role="operator")
    assert staff_client.get(CSV, params=params).status_code == 403
