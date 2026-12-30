from datetime import datetime, time, timedelta
from uuid import uuid4

from sqlalchemy import func, select

from tmi_admin.core.errors import forbidden, not_found
from tmi_admin.db.base import utcnow
from tmi_admin.modules.admin.actions.schemas import ActionRequest
from tmi_admin.modules.admin.actions.service import apply_action, audit, conflict
from tmi_admin.modules.admin.service import page, timestamp
from tmi_admin.modules.analytics.repository import analytics
from tmi_admin.modules.moderation.models import Action, Appeal, DetectionPolicy, Incident


def appeals(db, user, status, limit, cursor, number=None):
    stmt = select(Appeal)
    if status:
        stmt = stmt.where(Appeal.status == status)
    result = page(
        db,
        stmt,
        Appeal,
        limit,
        cursor,
        lambda a: {
            "id": a.id,
            "action_id": a.action_id,
            "status": a.status,
            "reason": a.reason,
            "decision_note": a.decision_note,
            "created_at": timestamp(a.created_at),
            "mine": a.user_id == user.id,
        },
        number,
    )
    ids = [r["action_id"] for r in result["items"]]
    actions = {a.id: a for a in db.scalars(select(Action).where(Action.id.in_(ids)))}
    for item in result["items"]:
        a = actions[item["action_id"]]
        item.update(
            action=a.action_type,
            original=a.reason,
            target_type=a.target_type,
            target_id=a.target_id,
            can_review=not item.pop("mine") and a.operator_id != user.id,
        )
    return result


def decide(db, user, appeal_id, payload):
    row = db.get(Appeal, appeal_id, with_for_update=True, populate_existing=True)
    if not row:
        raise not_found()
    original = db.get(Action, row.action_id)
    if user.id in (original.operator_id, row.user_id):
        raise forbidden()
    if row.status not in ("received", "in_review"):
        if (row.status, row.decision_note, row.reviewer_id) == (
            payload.status,
            payload.decision_note,
            user.id,
        ):
            return {"status": row.status}
        raise conflict()
    audit(db, user, "appeal", "appeal", row.id, row.status, payload.status, payload.decision_note)
    row.status = payload.status
    row.reviewer_id = user.id
    row.decision_note = payload.decision_note
    row.decided_at = utcnow()
    undo = {"hide": "restore", "suspend": "unsuspend"}.get(original.action_type)
    if payload.status == "reversed" and undo:
        subsequent = db.scalar(
            select(Action.id)
            .where(
                Action.target_type == original.target_type,
                Action.target_id == original.target_id,
                Action.id > original.id,
                Action.action_type.in_((original.action_type, undo)),
            )
            .limit(1)
            .with_for_update()
        )
        if subsequent:
            raise conflict()
        request = ActionRequest(
            target_id=original.target_id,
            target_type=original.target_type,
            action_type=undo,
            reason=payload.decision_note,
        )
        apply_action(db, user, request, str(uuid4()), reverts_id=original.id)
    else:
        db.commit()
    return {"status": payload.status}


def quality(db):
    # 성공한 배치가 없으면 기존 실시간 검토 결과를 유지한다.
    last = (utcnow() + timedelta(hours=9)).date() - timedelta(days=1)
    runs = analytics(
        db,
        "SELECT partition_dt FROM tmi_admin.pipeline_runs "
        "WHERE job = 'safety_daily' AND status = 'success' AND partition_dt = :day LIMIT 1",
        day=last,
    )
    if runs:
        end = datetime.combine(last + timedelta(days=1), time.min) - timedelta(hours=9)
        rows = analytics(
            db,
            "SELECT rule_code, SUM(new_incidents) AS incidents, SUM(raw_hits) AS hits, "
            "SUM(confirmed) AS confirmed, SUM(false_positive) AS false_positive "
            "FROM tmi_admin.incident_summary WHERE bucket_start >= :start AND bucket_start < :end "
            "GROUP BY rule_code ORDER BY rule_code",
            start=end - timedelta(days=7),
            end=end,
        )
        return {
            "through": last.isoformat(),
            "policies": {
                row["rule_code"]: {
                    "incidents": int(row["incidents"]),
                    "hits": int(row["hits"]),
                    "actioned": int(row["confirmed"]),
                    "dismissed": int(row["false_positive"]),
                }
                for row in rows
            },
        }
    cutoff = utcnow() - timedelta(days=7)
    rows = db.execute(
        select(DetectionPolicy.rule_code, Incident.status, func.count())
        .join(Incident, Incident.policy_id == DetectionPolicy.id)
        .where(Incident.resolved_at >= cutoff, Incident.status.in_(("actioned", "dismissed")))
        .group_by(DetectionPolicy.rule_code, Incident.status)
    )
    result = {}
    for code, state, count in rows:
        result.setdefault(code, {"actioned": 0, "dismissed": 0})[state] = count
    return {"policies": result}
