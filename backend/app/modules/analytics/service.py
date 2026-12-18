from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.base import utcnow
from app.modules.accounts.models import User
from app.modules.admin.access import ANALYTICS, OPERATIONS
from app.modules.moderation.models import Report
from app.modules.posts.models import Post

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
            select(func.count(Post.id)).where(Post.created_at >= start, Post.created_at <= now)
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
