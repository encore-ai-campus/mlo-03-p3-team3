from typing import Literal

from fastapi import APIRouter

from tmi_admin.common.deps import Db
from tmi_admin.core.pagination import DEFAULT_LIMIT, Limit, PageNumber
from tmi_admin.modules.admin.access import Operator
from tmi_admin.modules.admin.detection import service

router = APIRouter()


@router.get("/incidents")
def queue(
    user: Operator,
    db: Db,
    source: Literal["report", "content_rule", "anomaly_rule"] | None = None,
    status: Literal["open", "in_review", "dismissed", "actioned"] | None = None,
    severity: Literal["low", "medium", "high", "critical"] | None = None,
    assignee: Literal["me", "none"] | None = None,
    cursor: str | None = None,
    limit: Limit = DEFAULT_LIMIT,
    page: PageNumber = None,
) -> dict:
    return service.queue(db, user, source, status, severity, assignee, cursor, limit, page)


@router.post("/detection/scans")
def scan(user: Operator, db: Db) -> dict:
    return service.scan(db, user)


@router.get("/queue-counts")
def counts(db: Db, user: Operator) -> dict:
    return service.queue_counts(db)
