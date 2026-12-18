from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.common.middleware import request_id_var
from app.common.outbox import write_event
from app.core.errors import AppError, forbidden, not_found
from app.db.base import utcnow
from app.modules.accounts.models import User, UserSession
from app.modules.admin.actions.schemas import ActionRequest
from app.modules.admin.models import AuditLog
from app.modules.moderation.models import Action
from app.modules.posts.models import Post


def audit(db, actor, action, target_type, target_id, before, after, reason):
    db.add(
        AuditLog(
            actor_id=actor.id,
            action=action,
            target_type=target_type,
            target_id=target_id,
            before_state=before,
            after_state=after,
            reason=reason,
            request_id=request_id_var.get(),
        )
    )


def conflict():
    return AppError(
        409, "INVALID_STATE", "이미 처리되었거나 상태가 달라졌습니다. 다시 확인해 주세요."
    )


def change_post(db, payload):
    post = db.get(Post, payload.target_id, with_for_update=True, populate_existing=True)
    if not post:
        raise not_found()
    before, after = ("active", "hidden") if payload.action_type == "hide" else ("hidden", "active")
    if post.status != before or post.deleted_at is not None:
        raise conflict()
    post.status = after
    post.version += 1
    return before, after


def change_account(db, payload):
    user = db.get(User, payload.target_id, with_for_update=True, populate_existing=True)
    if not user:
        raise not_found()
    if user.role != "member":
        raise forbidden()
    now = utcnow()
    suspend = payload.action_type == "suspend"
    if user.status == "withdrawn" or suspend == user.is_suspended(now):
        raise conflict()
    if suspend and payload.expires_at <= now:
        raise AppError(422, "INVALID_EXPIRY", "미래의 정지 만료 시각을 지정하세요.")
    before = user.status
    user.status = "suspended" if suspend else "active"
    user.suspended_until = payload.expires_at
    if suspend:
        db.execute(
            update(UserSession)
            .where(UserSession.user_id == user.id, UserSession.revoked_at.is_(None))
            .values(revoked_at=now)
        )
    return before, user.status


def response(action):
    return {
        "id": action.id,
        "action_type": action.action_type,
        "created_at": action.created_at.isoformat() + "Z",
    }


def replay(row, user, payload):
    if row.operator_id != user.id or any(
        getattr(row, k) != v for k, v in payload.model_dump().items()
    ):
        raise AppError(409, "KEY_REUSED", "다른 요청에 사용된 키입니다.")
    return response(row)


def apply_action(db: Session, user: User, payload: ActionRequest, key: str) -> dict:
    previous = select(Action).where(Action.idempotency_key == key)
    if existing := db.scalar(previous):
        return replay(existing, user, payload)
    action = Action(operator_id=user.id, idempotency_key=key, **payload.model_dump())
    db.add(action)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        if existing := db.scalar(previous):
            return replay(existing, user, payload)
        raise
    change = change_account if payload.target_type == "user" else change_post
    before, after = change(db, payload)
    audit(
        db,
        user,
        action.action_type,
        action.target_type,
        action.target_id,
        before,
        after,
        action.reason,
    )
    write_event(
        db,
        "moderation.action_applied",
        "moderation_action",
        action.id,
        {"action_id": action.id, "type": action.action_type, "target_id": action.target_id},
    )
    result = response(action)
    db.commit()
    return result
