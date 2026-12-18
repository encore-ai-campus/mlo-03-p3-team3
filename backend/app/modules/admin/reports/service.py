from sqlalchemy import select, update

from app.core.errors import not_found
from app.modules.admin.actions.service import audit, conflict, get_incident
from app.modules.admin.service import page, timestamp
from app.modules.moderation.models import Action, Incident, Report
from app.modules.posts.models import Post


def summary(report):
    return {
        "id": report.id,
        "target_id": report.target_id,
        "reason_code": report.reason_code,
        "status": report.status,
        "incident_id": report.incident_id,
        "created_at": timestamp(report.created_at),
    }


def reports(db, limit, cursor, status):
    stmt = select(Report).where(Report.target_type == "post")
    if status:
        stmt = stmt.where(Report.status == status)
    return page(db, stmt, Report, limit, cursor, summary)


def detail(db, user, incident_id, reveal=False):
    case = get_incident(db, incident_id)
    post = db.get(Post, case.target_id)
    available = post and post.status != "deleted" and post.deleted_at is None
    preview = {"masked": True, "status": post.status if available else "deleted"}
    if reveal and available:
        preview.update(masked=False, title=post.title, content=post.content)
        audit(db, user, "reveal", "post", post.id, post.status, post.status, "신고 검토 원문 확인")
    linked = db.scalars(select(Report).where(Report.incident_id == case.id).order_by(Report.id))
    actions = db.scalars(select(Action).where(Action.incident_id == case.id).order_by(Action.id))
    result = {
        "id": case.id,
        "target_id": case.target_id,
        "status": case.status,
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
    report = db.get(Report, report_id, with_for_update=True, populate_existing=True)
    if not report or report.target_type != "post":
        raise not_found()
    if report.incident_id is not None or report.status not in ("received", "pending"):
        raise conflict()
    case = Incident(target_type="post", target_id=report.target_id, detected_at=report.created_at)
    db.add(case)
    db.flush()
    report.incident_id = case.id
    db.flush()
    return assign(db, user, case.id)
