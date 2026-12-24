from sqlalchemy import func, select

from tmi_admin.modules.accounts.models import User
from tmi_admin.modules.analytics.buckets import series, totals
from tmi_admin.modules.analytics.repository import analytics
from tmi_admin.modules.analytics.service import KST


def activity(rows):
    heat = [[None] * 24 for _ in range(7)]
    latest = {}
    for row in rows:
        name = row["metric"]
        if name == "active_users":
            local = row["bucket_start"] + KST
            cell = heat[local.weekday()][local.hour]
            heat[local.weekday()][local.hour] = max(cell or 0, row["value"])
        latest[name] = row["value"]
    return {"heat": heat, "latest": latest}


def report(db, w, role):
    states = dict(db.execute(select(User.status, func.count()).group_by(User.status)).all())
    rows = analytics(
        db,
        """SELECT metric,value,bucket_start FROM tmi_analytics.activity_hourly
        WHERE dimension='all' AND bucket_start>=:start AND bucket_start<:end
        ORDER BY bucket_start""",
        start=w.start,
        end=w.end,
    )
    left = db.scalar(
        select(func.count())
        .select_from(User)
        .where(User.withdrawn_at >= w.start, User.withdrawn_at < w.end)
    )
    return {
        "states": states,
        "total": sum(states.values()),
        "withdrawn": left,
        **totals(db, w, {"joined": User}),
        "series": series(db, w, User.created_at),
        **activity(rows),
    }
