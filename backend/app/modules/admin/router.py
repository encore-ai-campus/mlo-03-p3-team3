from fastapi import APIRouter

from app.modules.admin.access import ANALYTICS, OPERATIONS, Staff

router = APIRouter(prefix="/api/admin", tags=["admin"])


@router.get("/access")
def access(user: Staff) -> dict:
    sections = ["overview"]
    if user.role in OPERATIONS:
        sections.extend(["users", "posts", "reports", "audit"])
    if user.role in ANALYTICS:
        sections.append("statistics")
    return {"role": user.role, "sections": sections}
