from datetime import timedelta

from sqlalchemy import func, select

from tmi_admin.modules.accounts.models import User
from tmi_admin.modules.analytics.repository import analytics
from tmi_admin.modules.analytics.service import KST
from tmi_admin.modules.posts.models import Post

DAYS = (1, 7, 30)
STEPS = ("funnel_signup", "funnel_view", "funnel_create", "funnel_react")


def cohort_table(rows):
    groups = {}
    for r in rows:
        day = r["day_n"]
        if day not in DAYS:
            continue
        row = groups.setdefault(
            r["cohort_date"], {"date": r["cohort_date"], "size": r["cohort_size"], "days": {}}
        )
        size = r["cohort_size"]
        final = bool(r["is_final"])
        rate = round(100 * r["retained"] / size, 1) if final and size else None
        row["days"][day] = {
            "final": final,
            "rate": rate,
            "retained": r["retained"] if final else None,
        }
    return list(groups.values())


def report(db, w, role):
    rows = analytics(
        db,
        """SELECT cohort_date,day_n,cohort_size,retained,is_final
        FROM tmi_analytics.retention_cohort WHERE cohort_date BETWEEN :first AND :last
        ORDER BY cohort_date DESC,day_n""",
        first=(w.start + KST).date(),
        last=(w.end + KST - timedelta(microseconds=1)).date(),
    )
    snapshots = analytics(
        db,
        """SELECT bucket_start,metric,value,is_provisional
        FROM tmi_analytics.activity_hourly WHERE dimension='all' AND bucket_start>=:start
        AND bucket_start<:end AND metric IN
        ('funnel_signup','funnel_view','funnel_create','funnel_react')
        ORDER BY bucket_start DESC""",
        start=w.start,
        end=w.end,
    )
    latest = [r for r in snapshots if r["bucket_start"] == snapshots[0]["bucket_start"]]
    counts = {r["metric"]: r["value"] for r in latest}
    joined = (
        select(func.count())
        .select_from(User)
        .where(User.created_at >= w.start, User.created_at < w.end)
    )
    wrote = (
        select(Post.id)
        .where(
            Post.author_id == User.id, Post.created_at >= User.created_at, Post.created_at < w.end
        )
        .exists()
    )
    signups = db.scalar(joined)
    authors = db.scalar(joined.where(wrote))
    return {
        "cohorts": cohort_table(rows),
        "signups": signups,
        "authors": authors,
        "rate": round(100 * authors / signups, 1) if signups else None,
        "funnel": [counts.get(name) for name in STEPS],
        "snapshot": latest[0]["bucket_start"].isoformat() + "Z" if latest else None,
        "provisional": any(r["is_provisional"] for r in latest),
    }
