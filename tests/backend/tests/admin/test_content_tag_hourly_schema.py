"""#456 신규·증분·ORM의 테이블 정의와 자산이 일치해야 한다."""

from pathlib import Path

from sqlalchemy import CheckConstraint

from tmi_admin.modules.trends.models import ContentTagHourly

ROOT = Path(__file__).resolve().parents[4]


def test_content_tag_hourly_contract():
    model = ContentTagHourly.__table__
    installed = (ROOT / "database/schema/install.sql").read_text(encoding="utf-8")
    upgrade = (ROOT / "database/migrations/029_add_content_tag_hourly.sql").read_text(
        encoding="utf-8"
    )
    definition = upgrade.split("CREATE TABLE IF NOT EXISTS ")[1].split(";")[0]
    assert "CREATE TABLE " + definition + ";" in installed
    assert model.fullname == "tmi_admin.content_tag_hourly"
    assert list(model.primary_key.columns.keys()) == ["bucket_start", "tag_id"]
    assert [
        line.split("`")[1] for line in definition.splitlines() if line.startswith("    `")
    ] == list(model.columns.keys())
    assert all(not col.nullable for col in model.columns)
    assert {c.name for c in model.constraints if isinstance(c, CheckConstraint)} == set(
        ["ck_content_tag_counts", "ck_content_tag_hour", "ck_content_tag_provisional"]
    )
    for sql in (installed, upgrade):
        assert sql.count("('tmi_admin.content_tag_hourly', 'analytics', 'insight'") == 1
