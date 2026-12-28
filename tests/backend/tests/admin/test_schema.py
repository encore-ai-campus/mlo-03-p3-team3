from sqlalchemy import inspect

from tmi_admin.db.base import Base


def test_admin_tables(engine):
    schema = inspect(engine)
    for key in (
        "reports",
        "tmi_admin.moderation_incidents",
        "tmi_admin.moderation_actions",
        "tmi_admin.admin_audit_logs",
    ):
        # 다른 데이터베이스를 가리키는 외래키는 SQLite에 만들어지지 않아 모델에서 확인한다.
        table = Base.metadata.tables[key]
        assert schema.has_table(table.name)
        assert table.foreign_keys
    assert ["idempotency_key"] in [
        key["column_names"] for key in schema.get_unique_constraints("moderation_actions")
    ]
