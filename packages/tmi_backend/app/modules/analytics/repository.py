"""조회 전용 분석 스키마. 개발용 SQLite에는 별도 집계 DB가 없다."""

from sqlalchemy import text


def analytics(db, sql, **params):
    if db.get_bind().dialect.name == "sqlite":
        return []
    return db.execute(text(sql), params).mappings().all()


def freshness(db):
    rows = analytics(
        db,
        """SELECT pipeline, computed_at, GREATEST(lag_seconds,
       TIMESTAMPDIFF(SECOND,computed_at,UTC_TIMESTAMP())) AS lag_seconds
       FROM tmi_analytics.aggregation_freshness""",
    )
    if not rows:
        return {"state": "missing", "computed_at": None, "lag_seconds": None}
    lag = max(row["lag_seconds"] for row in rows)
    return {
        "state": (
            "demo"
            if any(row["pipeline"] == "local_console_demo" for row in rows)
            else "delayed"
            if lag >= 300
            else "ready"
        ),
        "computed_at": min(row["computed_at"] for row in rows).isoformat() + "Z",
        "lag_seconds": lag,
    }
