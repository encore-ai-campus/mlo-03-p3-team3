from datetime import timedelta

from sqlalchemy import func, select

from tmi_admin.core.errors import forbidden
from tmi_admin.core.pagination import read_page
from tmi_admin.db.base import utcnow
from tmi_admin.modules.admin.actions.service import audit
from tmi_admin.modules.admin.service import timestamp
from tmi_admin.modules.ads.models import WAITING_CAMPAIGN, WAITING_REVIEW, AdCampaign, AdCreative
from tmi_admin.modules.moderation.models import (
    OPEN_REPORT_STATUSES,
    Appeal,
    DetectionPolicy,
    Incident,
    Report,
)
from tmi_admin.modules.posts.models import Comment, Post


def queue(db, user, source, status, severity, assignee, cursor, limit, number=None):
    stmt = select(Incident, DetectionPolicy).outerjoin(
        DetectionPolicy, DetectionPolicy.id == Incident.policy_id
    )
    for field, value in (
        (Incident.source, source),
        (Incident.severity, severity),
        (Incident.status, status),
    ):
        if value:
            stmt = stmt.where(field == value)
    if assignee:
        stmt = stmt.where(Incident.assignee_id == (user.id if assignee == "me" else None))
    items, place = read_page(db, stmt, Incident.detected_at, Incident.id, limit, cursor, number)
    return {
        "items": [
            {
                "id": i.id,
                "incident_id": i.id,
                "target_id": i.target_id,
                "target_type": i.target_type,
                "severity": i.severity,
                "status": i.status,
                "source": i.source,
                "assigned": i.assignee_id is not None,
                "rule": p.rule_code if p else "신고",
                "version": p.version if p else None,
                "observed": i.observed_value,
                "threshold": i.threshold_value,
                "window_seconds": p.window_seconds if p else None,
                "count": i.hit_count,
                "ads": i.evidence if p and p.rule_code == "N09" else None,
                "created_at": timestamp(i.detected_at),
            }
            for i, p in items
        ],
        **place,
    }


def rule_value(p, text):
    """금칙어(M02)가 나온 횟수나 링크(M03) 수. 광고 소재 심사에서도 쓴다."""
    text = text.casefold()
    if p.rule_code == "M02":
        words = p.config.get("terms", []) if isinstance(p.config, dict) else []
        return sum(text.count(t.casefold()) for t in words if isinstance(t, str) and t)
    return text.count("https://") + text.count("http://")


def candidates(db, p, now):
    start = now - timedelta(seconds=p.window_seconds)
    if p.rule_code in ("N01", "N02"):
        model = Comment if p.rule_code == "N01" else Post
        count = func.count(model.id)
        grouped = (
            select(model.author_id, count, func.min(model.created_at))
            .where(model.created_at >= start, model.created_at <= now, model.status == "active")
            .group_by(model.author_id)
            .having(count >= p.threshold)
        )
        bucket = int((now - now.replace(hour=0, minute=0, second=0, microsecond=0)).total_seconds())
        for uid, value, first in db.execute(grouped):
            yield ("user", uid, None, value, first, f"{now.date()}:{bucket // p.window_seconds}")
    elif p.rule_code in ("M02", "M03") and p.target in ("post", "comment"):
        model = Post if p.target == "post" else Comment
        stmt = (
            select(model)
            .where(model.status == "active", model.updated_at >= start, model.updated_at <= now)
            .order_by(model.updated_at.desc(), model.id.desc())
            .limit(1000)
        )
        for row in db.scalars(stmt):
            value = rule_value(p, getattr(row, "title", "") + " " + row.content)
            if value >= p.threshold:
                yield (p.target, row.id, row.version, value, row.updated_at, str(row.version))


def scan(db, user):
    if user.role != "admin":
        raise forbidden()
    now = utcnow()
    created = 0
    policies = db.scalars(
        select(DetectionPolicy)
        .where(
            DetectionPolicy.is_active.is_(True),
            DetectionPolicy.window_seconds > 0,
            # 검색과 광고 노출 기록은 DB 수동 검사에 없으므로 Spark에서만 센다.
            DetectionPolicy.rule_code.not_in(("N04", "N09")),
        )
        .order_by(DetectionPolicy.id)
        .with_for_update()
    ).all()
    for p in policies:
        for target, ident, version, value, first, bucket in candidates(db, p, now):
            key = f"{p.id}:{target}:{ident}:{bucket}"
            exists = db.scalar(
                select(Incident.id).where(Incident.dedup_key == key).with_for_update()
            )
            if exists:
                continue
            db.add(
                Incident(
                    policy_id=p.id,
                    source="anomaly_rule" if target == "user" else "content_rule",
                    target_type=target,
                    target_id=ident,
                    target_version=version,
                    severity=p.severity,
                    dedup_key=key,
                    hit_count=value,
                    observed_value=value,
                    threshold_value=p.threshold,
                    detected_at=now,
                    first_event_at=first,
                    evidence={"window_seconds": p.window_seconds},
                )
            )
            created += 1
    audit(db, user, "scan", "user", user.id, {}, {"created": created}, "탐지 규칙 실행")
    db.commit()
    return {"created": created, "policies": len(policies)}


def queue_counts(db):
    rows = db.execute(
        select(Incident.source, func.count(Incident.id))
        .where(Incident.status.in_(("open", "in_review")))
        .group_by(Incident.source)
    )
    groups = dict(rows.all())
    reports = db.scalar(
        select(func.count(Report.id)).where(Report.status.in_(OPEN_REPORT_STATUSES))
    )
    appeals = db.scalar(
        select(func.count(Appeal.id)).where(Appeal.status.in_(("received", "in_review")))
    )
    return {
        "posts": groups.get("content_rule", 0),
        "anomaly": groups.get("anomaly_rule", 0),
        "reports": reports,
        "appeals": appeals,
        "ads": db.scalar(select(func.count(AdCreative.id)).where(WAITING_REVIEW)),
        "campaigns": db.scalar(select(func.count(AdCampaign.id)).where(WAITING_CAMPAIGN)),
    }
