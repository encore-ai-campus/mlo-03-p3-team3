"""검색 품질 집계의 신규 설치 SQL, 조회 모델, 유효 범위를 확인한다."""

from datetime import datetime
from pathlib import Path

import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from tmi_admin.modules.analytics.models import SearchQualityHourly

ROOT = Path(__file__).resolve().parents[4]
AT = datetime(2026, 12, 28, 7)
ROW = dict(
    bucket_start=AT,
    keyword_id=11,
    searches=10,
    zero_results=2,
    clicks=5,
    clicked_searches=4,
    reacted_searches=1,
    is_provisional=False,
    computed_at=AT,
)


def test_quality_schema_matches_installation():
    table = SearchQualityHourly.__table__
    sql = (ROOT / "database/schema/install.sql").read_text(encoding="utf-8")
    body = sql.split("CREATE TABLE `search_quality_hourly` (")[1].split(") ENGINE=")[0]
    columns = [line.split("`")[1] for line in body.splitlines() if line.startswith("    `")]
    assert columns == list(table.columns.keys()) == list(ROW)
    assert all(not c.nullable for c in table.columns)
    assert table.schema == "tmi_admin"
    assert list(table.primary_key.columns.keys()) == ["bucket_start", "keyword_id"]
    assert "'tmi_admin.search_quality_hourly', 'analytics', 'insight'" in sql


def test_search_quality_is_one_row_per_keyword_and_hour(engine):
    with Session(engine) as db:
        db.add(SearchQualityHourly(**ROW))
        db.commit()
        assert db.get(SearchQualityHourly, (AT, 11)).clicks == 5
        db.add(SearchQualityHourly(**ROW))
        with pytest.raises(IntegrityError):
            db.commit()


@pytest.mark.parametrize(
    "changes",
    [
        {"keyword_id": 0},
        {"searches": 0, "zero_results": 0, "clicked_searches": 0, "reacted_searches": 0},
        {"zero_results": 11},
        {"clicked_searches": 9, "clicks": 9},
        {"clicked_searches": 6},
        {"reacted_searches": 5},
    ],
)
def test_search_quality_rejects_impossible_counts(engine, changes):
    with Session(engine) as db:
        db.add(SearchQualityHourly(**(ROW | changes)))
        with pytest.raises(IntegrityError):
            db.commit()


def test_upgrade_creates_the_same_table_and_registers_its_asset():
    upgrade = (ROOT / "database/migrations/027_add_search_quality_hourly.sql").read_text(
        encoding="utf-8"
    )
    install = (ROOT / "database/schema/install.sql").read_text(encoding="utf-8")
    definition = upgrade.split("CREATE TABLE IF NOT EXISTS ")[1].split(";")[0]
    assert "CREATE TABLE " + definition + ";" in install
    assert "USE `tmi_admin`;" in upgrade
    assert "('tmi_admin.search_quality_hourly', 'analytics', 'insight'" in upgrade
