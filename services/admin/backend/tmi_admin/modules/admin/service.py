from datetime import UTC

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from tmi_admin.core.errors import not_found
from tmi_admin.core.pagination import older_than, split_page
from tmi_admin.db.base import utcnow
from tmi_admin.modules.accounts.models import Profile, User
from tmi_admin.modules.admin.models import AuditLog
from tmi_admin.modules.moderation.models import Report
from tmi_admin.modules.posts.models import Post


def timestamp(value):
    return value.isoformat(timespec="seconds") + "Z" if value else None


def page(db: Session, stmt, model, limit, cursor, present):
    condition = older_than(model.created_at, model.id, cursor)
    if condition is not None:
        stmt = stmt.where(condition)
    rows = list(
        db.scalars(stmt.order_by(model.created_at.desc(), model.id.desc()).limit(limit + 1))
    )
    items, token = split_page(rows, limit, lambda row: (row.created_at, row.id))
    return {"items": [present(row) for row in items], "next_cursor": token}


def user_data(user: User):
    state = user.status
    if state == "suspended" and not user.is_suspended(utcnow()):
        state = "active"
    return {
        "id": user.id,
        "handle": user.handle,
        "nickname": user.profile.nickname,
        "role": user.role,
        "status": state,
        "created_at": timestamp(user.created_at),
        "last_active_at": timestamp(user.last_active_at),
        "suspended_until": timestamp(user.suspended_until) if state == "suspended" else None,
    }


def users(db, limit, cursor, q, status):
    stmt = select(User).join(Profile)
    if q:
        stmt = stmt.where(
            or_(
                User.handle.contains(q, autoescape=True),
                Profile.nickname.contains(q, autoescape=True),
            )
        )
    expired = (User.status == "suspended") & (User.suspended_until <= utcnow())
    if status == "active":
        stmt = stmt.where((User.status == "active") | expired)
    elif status == "suspended":
        stmt = stmt.where(
            User.status == "suspended",
            or_(User.suspended_until.is_(None), User.suspended_until > utcnow()),
        )
    elif status:
        stmt = stmt.where(User.status == status)
    return page(db, stmt, User, limit, cursor, user_data)


def user_detail(db, handle):
    user = db.scalar(select(User).where(User.handle == handle))
    if user is None:
        raise not_found()
    posts = db.scalar(
        select(func.count(Post.id)).where(Post.author_id == user.id, Post.status != "ad")
    )
    reports = db.scalar(
        select(func.count(Report.id)).where(
            Report.target_type == "user", Report.target_id == user.id
        )
    )
    history = db.scalars(
        select(AuditLog)
        .where(
            AuditLog.target_type == "user",
            AuditLog.target_id == user.id,
            AuditLog.action.in_(("suspend", "unsuspend", "warn")),
        )
        .order_by(AuditLog.id.desc())
        .limit(10)
    )
    return {
        **user_data(user),
        "post_count": posts,
        "report_count": reports,
        "history": [
            {"id": row.id, "action": row.action, "created_at": timestamp(row.created_at)}
            for row in history
        ],
    }


def post_data(post: Post):
    return {
        "id": post.id,
        "title": post.title if post.status != "deleted" else "삭제된 게시글",
        "author": post.author.handle if post.author else None,
        "status": post.status,
        "created_at": timestamp(post.created_at),
    }


def posts(db, limit, cursor, q, status):
    # 광고용 글은 광고 관리에서 다룬다.
    stmt = select(Post).where(Post.status != "ad")
    if q:
        stmt = stmt.where(
            Post.status != "deleted",
            or_(
                Post.title.contains(q, autoescape=True),
                Post.author.has(User.handle.contains(q, autoescape=True)),
            ),
        )
    if status:
        stmt = stmt.where(Post.status == status)
    return page(db, stmt, Post, limit, cursor, post_data)


def post_detail(db, post_id):
    post = db.get(Post, post_id)
    if not post:
        raise not_found()
    return {**post_data(post), "content": post.content if post.status != "deleted" else None}


def audit_data(row):
    return {
        "id": row.id,
        "actor_id": row.actor_id,
        "action": row.action,
        "target_type": row.target_type,
        "target_id": str(row.target_id) if row.action == "creator.review" else row.target_id,
        "before_state": row.before_state,
        "after_state": row.after_state,
        "reason": row.reason,
        "request_id": row.request_id,
        "created_at": timestamp(row.created_at),
    }


def audit_history(db, user, limit, cursor, actor, action, target_type, target_id, start, end):
    stmt = select(AuditLog)
    if user.role != "admin":
        stmt = stmt.where(AuditLog.actor_id == user.id)
    if actor:
        stmt = stmt.join(User, User.id == AuditLog.actor_id).where(
            User.handle.contains(actor, autoescape=True)
        )
    for column, value in (
        (AuditLog.action, action),
        (AuditLog.target_type, target_type),
        (AuditLog.target_id, target_id),
    ):
        if value is not None:
            stmt = stmt.where(column == value)
    if start:
        stmt = stmt.where(AuditLog.created_at >= start.astimezone(UTC).replace(tzinfo=None))
    if end:
        stmt = stmt.where(AuditLog.created_at < end.astimezone(UTC).replace(tzinfo=None))
    result = page(db, stmt, AuditLog, limit, cursor, audit_data)
    ids = {row["actor_id"] for row in result["items"]}
    handles = dict(db.execute(select(User.id, User.handle).where(User.id.in_(ids))).all())
    for row in result["items"]:
        row["actor"] = handles.get(row.pop("actor_id"))
    return result
