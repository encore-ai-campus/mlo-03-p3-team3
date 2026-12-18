from fastapi import APIRouter

from app.modules.admin import models as audit_models  # noqa: F401
from app.modules.admin.access import ANALYTICS, OPERATIONS, Staff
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
