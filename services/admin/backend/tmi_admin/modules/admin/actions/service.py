from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from tmi_admin.common.middleware import request_id_var
from tmi_admin.common.outbox import write_event
from tmi_admin.core.errors import AppError, forbidden, not_found
from tmi_admin.db.base import utcnow
from tmi_admin.modules.accounts.models import User, UserSession
from tmi_admin.modules.admin.actions.schemas import ActionRequest
from tmi_admin.modules.admin.models import AuditLog
from tmi_admin.modules.moderation.models import OPEN_REPORT_STATUSES, Action, Incident, Report
from tmi_admin.modules.posts.events import record_comment, record_post
from tmi_admin.modules.posts.models import Comment, Post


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


def lock_parent_post(db, comment_id):
    """댓글을 잠그기 전에 부른다. 댓글을 쓰고 지울 때와 같은 순서(글 → 댓글)로 잠근다.

    순서가 다르면 서로를 기다리다 한쪽이 실패한다.
    """
    post_id = db.scalar(select(Comment.post_id).where(Comment.id == comment_id))
    if post_id is None:
        raise not_found()
    return db.get(Post, post_id, with_for_update=True, populate_existing=True)


def change_post(db, payload):
    model = Comment if payload.target_type == "comment" else Post
    if model is Comment:
        parent = lock_parent_post(db, payload.target_id)
        if not parent or parent.status == "deleted":
            raise conflict()
    post = db.get(model, payload.target_id, with_for_update=True, populate_existing=True)
    if not post:
        raise not_found()
    before, after = ("active", "hidden") if payload.action_type == "hide" else ("hidden", "active")
    if post.status != before or post.deleted_at is not None:
        raise conflict()
    post.status = after
    post.version += 1
    change = "hidden" if after == "hidden" else "restored"
    record = record_comment if model is Comment else record_post
    record(db, f"{payload.target_type}.{change}", post)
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


def get_incident(db, incident_id, *, lock=False):
    incident = db.get(Incident, incident_id, with_for_update=lock, populate_existing=lock)
    if not incident or incident.target_type not in ("post", "comment", "user"):
        raise not_found()
    return incident


def resolve_incident(db, incident, user, payload):
    if incident.status != "in_review":
        raise conflict()
    if incident.assignee_id != user.id:
        raise forbidden()
    if payload.action_type != "dismiss" and (incident.target_type, incident.target_id) != (
        payload.target_type,
        payload.target_id,
    ):
        raise conflict()
    if (
        incident.target_version is not None
        and payload.action_type != "dismiss"
        and incident.target_type in ("post", "comment")
    ):
        model = Post if incident.target_type == "post" else Comment
        if model is Comment:
            lock_parent_post(db, incident.target_id)
        current = db.scalar(
            select(model.version).where(model.id == incident.target_id).with_for_update()
        )
        if current != incident.target_version:
            raise conflict()
    incident.status = "dismissed" if payload.action_type == "dismiss" else "actioned"
    incident.resolved_at = utcnow()
    db.execute(
        update(Report)
        .where(Report.incident_id == incident.id, Report.status.in_(OPEN_REPORT_STATUSES))
        .values(status=incident.status, resolved_at=incident.resolved_at)
    )


def apply_action(
    db: Session, user: User, payload: ActionRequest, key: str, *, reverts_id: int | None = None
) -> dict:
    previous = select(Action).where(Action.idempotency_key == key)
    if existing := db.scalar(previous):
        return replay(existing, user, payload)
    incident = None
    if payload.incident_id is not None:
        incident = get_incident(db, payload.incident_id, lock=True)
        # 다른 요청이 먼저 같은 키로 사건을 처리했다면 잠금 후 최신 결과를 반환한다.
        if existing := db.scalar(previous.with_for_update()):
            return replay(existing, user, payload)
        resolve_incident(db, incident, user, payload)
    action = Action(
        reverts_action_id=reverts_id,
        operator_id=user.id,
        idempotency_key=key,
        **payload.model_dump(),
    )
    db.add(action)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        if existing := db.scalar(previous):
            return replay(existing, user, payload)
        raise
    if payload.target_type == "incident":
        before, after = "in_review", incident.status
    elif payload.action_type == "warn":
        model = {"comment": Comment, "post": Post, "user": User}[payload.target_type]
        row = db.get(model, payload.target_id, with_for_update=True, populate_existing=True)
        if not row or row.status in ("withdrawn", "deleted"):
            raise conflict()
        if model is User and row.role != "member":
            raise forbidden()
        before = after = row.status
    elif payload.target_type == "user":
        before, after = change_account(db, payload)
    else:
        before, after = change_post(db, payload)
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
