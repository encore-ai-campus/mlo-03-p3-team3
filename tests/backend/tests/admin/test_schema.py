from sqlalchemy import inspect


def test_admin_tables(engine):
    schema = inspect(engine)
    for name in ("reports", "moderation_incidents", "moderation_actions", "admin_audit_logs"):
        assert schema.has_table(name)
        assert schema.get_foreign_keys(name)
    assert ["idempotency_key"] in [
        key["column_names"] for key in schema.get_unique_constraints("moderation_actions")
    ]
