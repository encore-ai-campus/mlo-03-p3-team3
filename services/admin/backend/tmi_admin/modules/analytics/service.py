from datetime import date, datetime, timedelta

from sqlalchemy import case, extract, func, select
from sqlalchemy.orm import Session

from tmi_admin.db.base import utcnow
from tmi_admin.modules.accounts.models import User
from tmi_admin.modules.admin.access import ANALYTICS, OPERATIONS
from tmi_admin.modules.moderation.models import Report
from tmi_admin.modules.posts.models import Post

KST = timedelta(hours=9)


def overview(db: Session, role: str) -> dict:
    now = utcnow()
    start = datetime.combine((now + KST).date(), datetime.min.time()) - KST
    metrics = {}
    result = {"metrics": metrics, "computed_at": now.isoformat() + "Z"}
    if role in ANALYTICS:
        metrics["users"] = db.scalar(select(func.count(User.id)).where(User.status != "withdrawn"))
        metrics["joined"] = db.scalar(
            select(func.count(User.id)).where(User.created_at >= start, User.created_at <= now)
        )
        metrics["posts"] = db.scalar(
            select(func.count(Post.id)).where(
                Post.created_at >= start, Post.created_at <= now, Post.status != "ad"
            )
        )
    if role in OPERATIONS:
        metrics["pending"] = db.scalar(
            select(func.count(Report.id)).where(
                Report.status.in_(("received", "pending", "in_review"))
            )
        )
        recent = db.scalars(
            select(Report).order_by(Report.created_at.desc(), Report.id.desc()).limit(5)
        )
        result["recent"] = [
            {
                "id": row.id,
                "reason": row.reason_code,
                "status": row.status,
                "target_type": row.target_type,
                "target_id": row.target_id,
                "created_at": row.created_at.isoformat() + "Z",
            }
            for row in recent
        ]
    return result


def trend(db: Session, metric: str, days: int) -> dict:
    now = utcnow()
    start = (now + KST).date() - timedelta(days=days - 1)
    column = User.created_at if metric == "joins" else Post.created_at
    counts = {start + timedelta(days=i): 0 for i in range(days)}
    # UTC 15시부터는 한국에서 다음 날이다. DB별 시간대 설정에 의존하지 않는다.
    day = func.date(column).label("utc_day")
    rollover = case((extract("hour", column) >= 15, 1), else_=0).label("rollover")
    stmt = (
        select(day, rollover, func.count())
        .where(column >= datetime.combine(start, datetime.min.time()) - KST, column <= now)
        .group_by("utc_day", "rollover")
    )
    for utc_day, offset, count in db.execute(stmt):
        counts[date.fromisoformat(str(utc_day)) + timedelta(days=offset)] += count
    return {
        "metric": metric,
        "series": [{"day": day.isoformat(), "value": value} for day, value in counts.items()],
    }
