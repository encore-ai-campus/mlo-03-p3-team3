from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from tmi_admin.core.errors import forbidden, not_found
from tmi_admin.db.base import utcnow
from tmi_admin.modules.accounts.models import User, UserSession
from tmi_admin.modules.admin.actions.service import audit, conflict
from tmi_admin.modules.admin.service import timestamp
from tmi_admin.modules.moderation.models import DetectionPolicy


def describe(p):
    return {
        "id": p.id,
        "rule_code": p.rule_code,
        "version": p.version,
        "target": p.target,
        "window_seconds": p.window_seconds,
        "threshold": p.threshold,
        "severity": p.severity,
        "active": p.is_active,
        "terms": p.config.get("terms", []),
        "created_at": timestamp(p.created_at),
    }


def policies(db):
    rows = db.scalars(
        select(DetectionPolicy)
        .where(DetectionPolicy.rule_code.in_(("M02", "M03", "N01", "N02", "N04", "N09")))
        .order_by(DetectionPolicy.rule_code, DetectionPolicy.version.desc())
    )
    return {"items": [describe(p) for p in rows]}


def save(db, user, payload):
    rows = db.scalars(
        select(DetectionPolicy)
        .where(DetectionPolicy.rule_code == payload.rule_code)
        .order_by(DetectionPolicy.version.desc())
        .with_for_update()
    ).all()
    if (rows[0].version if rows else 0) != payload.base_version:
        raise conflict()
    previous = describe(rows[0]) if rows else {}
    for old in rows:
        old.is_active = False
    p = DetectionPolicy(
        rule_code=payload.rule_code,
        version=payload.base_version + 1,
        target=payload.target,
        window_seconds=payload.window_seconds,
        threshold=payload.threshold,
        severity=payload.severity,
        is_active=payload.active,
        config={"terms": payload.terms},
        created_by=user.id,
    )
    try:
        db.add(p)
        db.flush()
        result = describe(p)
        audit(db, user, "policy", "policy", p.id, previous, result, payload.reason)
        db.commit()
        return result
    except IntegrityError as exc:
        db.rollback()
        raise conflict() from exc


def assign(db, user, handle, payload):
    target = db.scalar(select(User).where(User.handle == handle).with_for_update())
    if not target:
        raise not_found()
    if target.id == user.id or target.role not in ("operator", "analyst", "member"):
        raise forbidden()
    if target.role != payload.expected or target.role == payload.role or target.status != "active":
        raise conflict()
    audit(db, user, "role", "user", target.id, target.role, payload.role, payload.reason)
    target.role = payload.role
    db.execute(
        update(UserSession)
        .where(UserSession.user_id == target.id, UserSession.revoked_at.is_(None))
        .values(revoked_at=utcnow())
    )
    db.commit()
    return {"role": payload.role}
