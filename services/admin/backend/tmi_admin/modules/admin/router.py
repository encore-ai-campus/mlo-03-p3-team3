from typing import Annotated, Literal

from fastapi import APIRouter, Query
from pydantic import AwareDatetime

from tmi_admin.common.deps import Db
from tmi_admin.core.config import settings
from tmi_admin.core.pagination import DEFAULT_LIMIT, Limit, PageNumber
from tmi_admin.modules.admin import service
from tmi_admin.modules.admin.access import ANALYTICS, OPERATIONS, Operator, Staff
from tmi_admin.modules.admin.actions.router import router as actions_router
from tmi_admin.modules.admin.appeals.router import router as appeals_router
from tmi_admin.modules.admin.creators.router import router as creators_router
from tmi_admin.modules.admin.detection.router import router as detection_router
from tmi_admin.modules.admin.policies.router import router as policies_router
from tmi_admin.modules.admin.reports.router import router as reports_router
from tmi_admin.modules.ads.admin.router import router as ads_router
from tmi_admin.modules.analytics.router import router as analytics_router
from tmi_admin.modules.search.router import router as keyword_router

router = APIRouter(prefix="/api/admin", tags=["admin"])
router.include_router(analytics_router)
router.include_router(keyword_router)
router.include_router(actions_router)
router.include_router(reports_router)
router.include_router(policies_router)
router.include_router(detection_router)
router.include_router(appeals_router)
router.include_router(ads_router)
router.include_router(creators_router)


@router.get("/access")
def access(user: Staff) -> dict:
    sections = ["overview"]
    if user.role in OPERATIONS:
        sections.extend(["users", "posts", "reports", "audit"])
    if user.role in ANALYTICS:
        sections.append("statistics")
    if settings.creator_growth_enabled:
        sections.append("creators")
    return {"role": user.role, "sections": sections}


@router.get("/users")
def list_users(
    user: Operator,
    db: Db,
    limit: Limit = DEFAULT_LIMIT,
    cursor: str | None = None,
    page: PageNumber = None,
    q: Annotated[str, Query(max_length=80)] = "",
    status: Literal["active", "suspended", "withdrawn"] | None = None,
) -> dict:
    return service.users(db, limit, cursor, q.strip(), status, page)


@router.get("/users/{handle}")
def get_user(handle: str, user: Operator, db: Db) -> dict:
    return service.user_detail(db, handle)


@router.get("/posts")
def list_posts(
    user: Operator,
    db: Db,
    limit: Limit = DEFAULT_LIMIT,
    cursor: str | None = None,
    page: PageNumber = None,
    q: Annotated[str, Query(max_length=80)] = "",
    status: Literal["active", "hidden", "deleted"] | None = None,
) -> dict:
    return service.posts(db, limit, cursor, q.strip(), status, page)


@router.get("/posts/{post_id}")
def get_post(post_id: int, user: Operator, db: Db) -> dict:
    return service.post_detail(db, post_id)


@router.get("/audit")
def audit_history(
    user: Operator,
    db: Db,
    limit: Limit = DEFAULT_LIMIT,
    cursor: str | None = None,
    page: PageNumber = None,
    actor: Annotated[str, Query(max_length=80)] = "",
    action: Annotated[str | None, Query(max_length=32)] = None,
    target_type: Literal[
        "user",
        "post",
        "incident",
        "comment",
        "policy",
        "appeal",
        "advertiser",
        "ad_campaign",
        "ad_group",
        "ad_creative",
        "search_keyword",
    ]
    | None = None,
    target_id: Annotated[int | None, Query(gt=0)] = None,
    start: Annotated[AwareDatetime | None, Query(alias="from")] = None,
    end: Annotated[AwareDatetime | None, Query(alias="to")] = None,
) -> dict:
    return service.audit_history(
        db, user, limit, cursor, actor.strip(), action, target_type, target_id, start, end, page
    )
