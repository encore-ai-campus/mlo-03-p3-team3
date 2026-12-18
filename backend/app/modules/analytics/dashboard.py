from sqlalchemy import func, select

from app.modules.accounts.models import User
from app.modules.admin.access import ANALYTICS, OPERATIONS
from app.modules.analytics.buckets import series, totals
from app.modules.analytics.repository import analytics
from app.modules.analytics.service import overview
from app.modules.moderation.models import Incident
from app.modules.posts.models import Comment, Post


def report(db, w, role):
    base = overview(db, role)
    data = {}
    if role in ANALYTICS:
        counts = totals(db, w, {"joined": User, "posts": Post, "comments": Comment})
        data.update(users=base["metrics"]["users"], **counts, series=series(db, w, Post.created_at))
        rows = analytics(
            db,
            """SELECT SUM(searches) AS volume FROM tmi_analytics.search_hourly
            WHERE bucket_start>=:start AND bucket_start<:end""",
            start=w.start,
            end=w.end,
        )
        data["searches"] = rows[0]["volume"] if rows else None
        latest = analytics(
            db,
            """SELECT value FROM tmi_analytics.activity_hourly
            WHERE metric='dau' AND dimension='all' AND bucket_start>=:start AND bucket_start<:end
            ORDER BY bucket_start DESC LIMIT 1""",
            start=w.start,
            end=w.end,
        )
        data["dau"] = latest[0]["value"] if latest else None
    if role in OPERATIONS:
        severity = db.execute(
            select(Incident.severity, func.count())
            .where(Incident.status.in_(("open", "in_review")))
            .group_by(Incident.severity)
        )
        data.update(
            pending=base["metrics"]["pending"],
            recent=base["recent"],
            severity={key or "unrated": value for key, value in severity},
        )
    return data
