"""#455 신규·증분·ORM의 테이블 정의와 자산이 일치해야 한다."""

from pathlib import Path

from sqlalchemy import CheckConstraint

from tmi_admin.modules.analytics.models import SearchRankHourly

ROOT = Path(__file__).resolve().parents[4]


def test_search_rank_hourly_contract():
    model = SearchRankHourly.__table__
    installed = (ROOT / "database/schema/install.sql").read_text(encoding="utf-8")
    upgrade = (ROOT / "database/migrations/028_add_search_rank_hourly.sql").read_text(
        encoding="utf-8"
    )
    definition = upgrade.split("CREATE TABLE IF NOT EXISTS ")[1].split(";")[0]
    assert "CREATE TABLE " + definition + ";" in installed
    assert model.fullname == "tmi_admin.search_rank_hourly"
    assert list(model.primary_key.columns.keys()) == ["bucket_start", "keyword_id"]
    assert [
        line.split("`")[1] for line in definition.splitlines() if line.startswith("    `")
    ] == list(model.columns.keys())
    assert all(not col.nullable for col in model.columns)
    assert {c.name for c in model.constraints if isinstance(c, CheckConstraint)} == set(
        ["ck_search_rank_counts", "ck_search_rank_hour", "ck_search_rank_provisional"]
    )
    for sql in (installed, upgrade):
        assert sql.count("('tmi_admin.search_rank_hourly', 'analytics', 'insight'") == 1
