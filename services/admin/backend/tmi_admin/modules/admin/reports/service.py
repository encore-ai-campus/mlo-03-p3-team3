from sqlalchemy import select, update

from tmi_admin.core.errors import not_found
from tmi_admin.modules.accounts.models import User
from tmi_admin.modules.admin.actions.service import audit, conflict, get_incident
from tmi_admin.modules.admin.service import page, timestamp
from tmi_admin.modules.moderation.models import Action, Incident, Report
from tmi_admin.modules.posts.models import Comment, Post


def summary(report):
    return {
        "id": report.id,
        "target_id": report.target_id,
        "target_type": report.target_type,
        "reason_code": report.reason_code,
        "status": report.status,
        "incident_id": report.incident_id,
        "created_at": timestamp(report.created_at),
    }


def reports(db, limit, cursor, status, number=None):
    stmt = select(Report)
    if status:
        stmt = stmt.where(Report.status == status)
    return page(db, stmt, Report, limit, cursor, summary, number)


def detail(db, user, incident_id, reveal=False):
    case = get_incident(db, incident_id)
    model = {"post": Post, "comment": Comment, "user": User}[case.target_type]
    post = db.get(model, case.target_id)
    available = (
        post
        and post.status not in ("deleted", "withdrawn")
        and not getattr(post, "deleted_at", None)
    )
    if available and model is Comment:
        parent = db.get(Post, post.post_id)
        available = parent and parent.status != "deleted"
    preview = {"masked": True, "status": post.status if available else "deleted"}
    changed = bool(
        available
        and case.target_version is not None
        and model is not User
        and case.target_version != post.version
    )
    if changed:
        reveal = False
    if reveal and available:
        if model is User:
            preview.update(masked=False, title="@" + post.handle, content=post.profile.nickname)
        else:
            preview.update(masked=False, title=getattr(post, "title", "댓글"), content=post.content)
        audit(
            db,
            user,
            "reveal",
            case.target_type,
            post.id,
            post.status,
            post.status,
            "신고 검토 원문 확인",
        )
    linked = db.scalars(select(Report).where(Report.incident_id == case.id).order_by(Report.id))
    actions = db.scalars(select(Action).where(Action.incident_id == case.id).order_by(Action.id))
    result = {
        "id": case.id,
        "target_type": case.target_type,
        "target_id": case.target_id,
        "status": case.status,
        "changed": changed,
        "mine": case.assignee_id == user.id,
        "content_preview": preview,
        "reports": [{**summary(r), "detail": r.detail} for r in linked],
        "actions": [
            {"action": a.action_type, "reason": a.reason, "created_at": timestamp(a.created_at)}
            for a in actions
        ],
    }
    if reveal and available:
        db.commit()
    return result


def assign(db, user, incident_id):
    case = get_incident(db, incident_id, lock=True)
    if case.status != "open" or case.assignee_id not in (None, user.id):
        raise conflict()
    case.status = "in_review"
    case.assignee_id = user.id
    db.execute(
        update(Report)
        .where(Report.incident_id == case.id, Report.status.in_(("received", "pending")))
        .values(status=case.status)
    )
    audit(db, user, "review", "incident", case.id, "open", case.status, "담당자 배정")
    db.flush()
    result = detail(db, user, case.id)
    db.commit()
    return result


def start_review(db, user, report_id):
    report = db.get(Report, report_id)
    if not report or report.target_type not in ("post", "comment", "user"):
        raise not_found()
    if report.incident_id is not None or report.status not in ("received", "pending"):
        raise conflict()
    batch = list(
        db.scalars(
            select(Report)
            .where(
                Report.incident_id.is_(None),
                Report.target_type == report.target_type,
                Report.target_id == report.target_id,
                Report.status.in_(("received", "pending")),
            )
            .order_by(Report.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    )
    if report not in batch:
        raise conflict()
    case = Incident(
        target_type=report.target_type,
        target_id=report.target_id,
        hit_count=len(batch),
        detected_at=min(row.created_at for row in batch),
    )
    db.add(case)
    db.flush()
    for row in batch:
        row.incident_id = case.id
    db.flush()
    return assign(db, user, case.id)
