from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    JSON,
    Boolean,
    Computed,
    ForeignKey,
    Integer,
    Numeric,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from tmi_admin.db.base import Base, BigId, TinyInt, UtcDateTime, utcnow


class DetectionPolicy(Base):
    __tablename__ = "detection_policies"
    __table_args__ = (UniqueConstraint("rule_code", "version"), {"schema": "tmi_admin"})

    id: Mapped[int] = mapped_column(BigId, primary_key=True)
    rule_code: Mapped[str] = mapped_column(String(20))
    version: Mapped[int] = mapped_column(Integer)
    target: Mapped[str] = mapped_column(String(20))
    window_seconds: Mapped[int] = mapped_column(Integer)
    threshold: Mapped[int] = mapped_column(Integer)
    severity: Mapped[str] = mapped_column(String(20))
    is_active: Mapped[bool] = mapped_column(Boolean)
    config: Mapped[dict] = mapped_column(JSON)
    created_by: Mapped[int] = mapped_column(BigId, ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)


class Incident(Base):
    __tablename__ = "moderation_incidents"
    __table_args__ = {"schema": "tmi_admin"}

    id: Mapped[int] = mapped_column(BigId, primary_key=True)
    target_type: Mapped[str] = mapped_column(String(20))
    target_id: Mapped[int] = mapped_column(BigId)
    status: Mapped[str] = mapped_column(String(20), default="open", index=True)
    source: Mapped[str] = mapped_column(String(20), default="report")
    policy_id: Mapped[int | None] = mapped_column(
        BigId, ForeignKey("tmi_admin.detection_policies.id")
    )
    target_version: Mapped[int | None] = mapped_column(Integer)
    severity: Mapped[str | None] = mapped_column(String(20))
    dedup_key: Mapped[str | None] = mapped_column(String(191), unique=True)
    hit_count: Mapped[int] = mapped_column(Integer, default=1)
    observed_value: Mapped[Decimal | None] = mapped_column(Numeric(24, 10))
    threshold_value: Mapped[Decimal | None] = mapped_column(Numeric(24, 10))
    evidence: Mapped[dict | None] = mapped_column(JSON(none_as_null=True))
    first_event_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
    assignee_id: Mapped[int | None] = mapped_column(BigId, ForeignKey("users.id"))
    detected_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)
    resolved_at: Mapped[datetime | None] = mapped_column(UtcDateTime)


# 진행 중인 신고 상태. 종결(actioned·dismissed)되면 같은 대상을 다시 신고할 수 있다.
OPEN_REPORT_STATUSES = ("received", "pending", "in_review")


class Report(Base):
    __tablename__ = "reports"
    __table_args__ = (
        # 같은 신고자가 같은 대상에 진행 중인 신고를 두 번 두지 못한다.
        UniqueConstraint(
            "reporter_id", "target_type", "target_id", "active_marker", name="uk_reports_active"
        ),
    )

    id: Mapped[int] = mapped_column(BigId, primary_key=True)
    reporter_id: Mapped[int] = mapped_column(BigId, ForeignKey("users.id"))
    target_type: Mapped[str] = mapped_column(String(20))
    target_id: Mapped[int] = mapped_column(BigId)
    reason_code: Mapped[str] = mapped_column(String(32))
    detail: Mapped[str] = mapped_column(String(500), default="")
    status: Mapped[str] = mapped_column(String(20), default="received", index=True)
    incident_id: Mapped[int | None] = mapped_column(
        BigId, ForeignKey("tmi_admin.moderation_incidents.id")
    )
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)
    resolved_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
    # 미종결이면 1, 종결이면 NULL인 생성 열. NULL은 유일 제약에서 서로 다르게 취급된다.
    active_marker: Mapped[int | None] = mapped_column(
        TinyInt,
        Computed(
            "CASE WHEN status IN ('received', 'pending', 'in_review') THEN 1 ELSE NULL END",
            persisted=True,
        ),
    )


class Action(Base):
    __tablename__ = "moderation_actions"
    __table_args__ = {"schema": "tmi_admin"}

    id: Mapped[int] = mapped_column(BigId, primary_key=True)
    incident_id: Mapped[int | None] = mapped_column(
        BigId, ForeignKey("tmi_admin.moderation_incidents.id")
    )
    reverts_action_id: Mapped[int | None] = mapped_column(
        BigId, ForeignKey("tmi_admin.moderation_actions.id")
    )
    operator_id: Mapped[int] = mapped_column(BigId, ForeignKey("users.id"))
    action_type: Mapped[str] = mapped_column(String(20))
    target_type: Mapped[str] = mapped_column(String(20))
    target_id: Mapped[int] = mapped_column(BigId)
    reason: Mapped[str] = mapped_column(String(500))
    idempotency_key: Mapped[str] = mapped_column(String(36), unique=True)
    expires_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)


class Appeal(Base):
    """이의제기 (ERD §6). 조치 하나에 한 번만 받는다."""

    __tablename__ = "appeals"

    id: Mapped[int] = mapped_column(BigId, primary_key=True)
    action_id: Mapped[int] = mapped_column(
        BigId, ForeignKey("tmi_admin.moderation_actions.id"), unique=True
    )
    user_id: Mapped[int] = mapped_column(BigId, ForeignKey("users.id"), index=True)
    reason: Mapped[str] = mapped_column(String(1000))
    status: Mapped[str] = mapped_column(String(20), default="received")
    reviewer_id: Mapped[int | None] = mapped_column(BigId, ForeignKey("users.id"), default=None)
    decision_note: Mapped[str | None] = mapped_column(String(500), default=None)
    decided_at: Mapped[datetime | None] = mapped_column(UtcDateTime, default=None)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)
