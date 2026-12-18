from typing import Literal

from fastapi import APIRouter

from app.common.deps import Db
from app.core.pagination import DEFAULT_LIMIT, Limit
from app.modules.admin.access import Operator
from app.modules.admin.appeals import service
from app.modules.admin.appeals.schemas import Decision

router = APIRouter()


@router.get("/appeals")
def appeals(
    db: Db,
    user: Operator,
    status: Literal["received", "in_review", "upheld", "reversed"] | None = None,
    limit: Limit = DEFAULT_LIMIT,
    cursor: str | None = None,
) -> dict:
    return service.appeals(db, user, status, limit, cursor)


@router.patch("/appeals/{appeal_id}")
def decide(appeal_id: int, payload: Decision, db: Db, user: Operator) -> dict:
    return service.decide(db, user, appeal_id, payload)


@router.get("/quality")
def quality(db: Db, user: Operator) -> dict:
    return service.quality(db)
