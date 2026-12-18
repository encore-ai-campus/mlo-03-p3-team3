from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.core.errors import not_found
from app.core.pagination import older_than, split_page
from app.db.base import utcnow
from app.modules.accounts.models import Profile, User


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
    return user_data(user)
