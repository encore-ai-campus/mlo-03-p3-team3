from typing import Literal

from fastapi import APIRouter

from tmi_admin.common.deps import Db
from tmi_admin.core.pagination import DEFAULT_LIMIT, Limit, PageNumber
from tmi_admin.modules.admin.access import Operator
from tmi_admin.modules.admin.appeals import service
from tmi_admin.modules.admin.appeals.schemas import Decision

router = APIRouter()


@router.get("/appeals")
def appeals(
    db: Db,
    user: Operator,
    status: Literal["received", "in_review", "upheld", "reversed"] | None = None,
    limit: Limit = DEFAULT_LIMIT,
    cursor: str | None = None,
    page: PageNumber = None,
) -> dict:
    return service.appeals(db, user, status, limit, cursor, page)


@router.patch("/appeals/{appeal_id}")
def decide(appeal_id: int, payload: Decision, db: Db, user: Operator) -> dict:
    return service.decide(db, user, appeal_id, payload)


@router.get("/quality")
def quality(db: Db, user: Operator) -> dict:
    return service.quality(db)
