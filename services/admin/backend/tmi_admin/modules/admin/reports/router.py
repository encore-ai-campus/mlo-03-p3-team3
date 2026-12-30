from typing import Literal

from fastapi import APIRouter

from tmi_admin.common.deps import Db
from tmi_admin.core.pagination import DEFAULT_LIMIT, Limit, PageNumber
from tmi_admin.modules.admin.access import Operator
from tmi_admin.modules.admin.reports import service
from tmi_admin.modules.admin.reports.schemas import Assignment

router = APIRouter()


@router.get("/reports")
def list_reports(
    user: Operator,
    db: Db,
    limit: Limit = DEFAULT_LIMIT,
    cursor: str | None = None,
    page: PageNumber = None,
    status: Literal["received", "pending", "in_review", "dismissed", "actioned"] | None = None,
) -> dict:
    return service.reports(db, limit, cursor, status, page)


@router.post("/reports/{report_id}/review")
def start_review(report_id: int, user: Operator, db: Db) -> dict:
    return service.start_review(db, user, report_id)


@router.get("/incidents/{incident_id}")
def detail(incident_id: int, user: Operator, db: Db, reveal: bool = False) -> dict:
    return service.detail(db, user, incident_id, reveal)


@router.patch("/incidents/{incident_id}")
def assign(incident_id: int, payload: Assignment, user: Operator, db: Db) -> dict:
    return service.assign(db, user, incident_id)
