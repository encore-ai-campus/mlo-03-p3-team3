from typing import Annotated, Literal

from fastapi import APIRouter, Query

from app.common.deps import Db
from app.core.pagination import DEFAULT_LIMIT, Limit
from app.modules.admin import models as audit_models  # noqa: F401
from app.modules.admin import service
from app.modules.admin.access import ANALYTICS, OPERATIONS, Operator, Staff
from app.modules.analytics.router import router as analytics_router
from app.modules.moderation import models as moderation_models  # noqa: F401

router = APIRouter(prefix="/api/admin", tags=["admin"])
router.include_router(analytics_router)


@router.get("/access")
def access(user: Staff) -> dict:
    sections = ["overview"]
    if user.role in OPERATIONS:
        sections.extend(["users", "posts", "reports", "audit"])
    if user.role in ANALYTICS:
        sections.append("statistics")
    return {"role": user.role, "sections": sections}


@router.get("/users")
def list_users(
    user: Operator,
    db: Db,
    limit: Limit = DEFAULT_LIMIT,
    cursor: str | None = None,
    q: Annotated[str, Query(max_length=80)] = "",
    status: Literal["active", "suspended", "withdrawn"] | None = None,
) -> dict:
    return service.users(db, limit, cursor, q.strip(), status)


@router.get("/users/{handle}")
def get_user(handle: str, user: Operator, db: Db) -> dict:
    return service.user_detail(db, handle)
