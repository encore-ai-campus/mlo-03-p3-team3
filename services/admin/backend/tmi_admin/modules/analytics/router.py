from typing import Annotated, Literal

from fastapi import APIRouter, Query

from tmi_admin.common.deps import Db
from tmi_admin.modules.admin.access import Analyst, Staff
from tmi_admin.modules.analytics import (
    content,
    dashboard,
    exports,
    interest,
    keywords,
    members,
    retention,
    search_conversion,
    search_export,
    search_ranking,
    surge,
)
from tmi_admin.modules.analytics.quality_alert import summary as search_warnings
from tmi_admin.modules.analytics.repository import freshness
from tmi_admin.modules.analytics.search_freshness import report as search_status
from tmi_admin.modules.analytics.service import overview, trend
from tmi_admin.modules.analytics.window import Window

router = APIRouter()


@router.get("/overview")
def get_overview(user: Staff, db: Db) -> dict:
    return overview(db, user.role)


@router.get("/stats/{metric}")
def statistics(
    metric: Literal["joins", "posts"],
    user: Analyst,
    db: Db,
    days: Annotated[int, Query(ge=1, le=30)] = 7,
) -> dict:
    return trend(db, metric, days)


@router.get("/freshness")
def get_freshness(user: Staff, db: Db) -> dict:
    return freshness(db)


@router.get("/freshness/search")
def get_search_freshness(user: Analyst, db: Db, window: Window) -> dict:
    return search_status(db, window)


@router.get("/dashboard")
def console_dashboard(db: Db, user: Staff, window: Window) -> dict:
    return dashboard.report(db, window, user.role)


@router.get("/members")
def console_members(db: Db, user: Analyst, window: Window) -> dict:
    return members.report(db, window, user.role)


@router.get("/content")
def console_content(db: Db, user: Analyst, window: Window) -> dict:
    return content.report(db, window, user.role)


@router.get("/content/interest")
def console_interest(db: Db, user: Analyst, window: Window) -> dict:
    return interest.report(db, window, user.role)


@router.get("/content/surge")
def console_surge(db: Db, user: Analyst) -> dict:
    return surge.report(db)


@router.get("/keywords/interest")
def search_interest(
    db: Db,
    user: Analyst,
    window: Window,
    keyword_id: Annotated[list[int], Query(min_length=1, max_length=3)],
) -> dict:
    return search_ranking.interest(db, window, keyword_id)


@router.get("/keywords/conversion")
def search_conversion_report(
    db: Db,
    user: Analyst,
    window: Window,
    scope: Literal["all", "posts", "users", "tags"] = "all",
) -> dict:
    return search_conversion.report(db, window, scope)


@router.get("/keywords")
def console_keywords(db: Db, user: Analyst, window: Window) -> dict:
    return keywords.report(db, window, user.role) | search_warnings(db, window)


@router.get("/retention")
def console_retention(db: Db, user: Analyst, window: Window) -> dict:
    return retention.report(db, window, user.role)


@router.get("/stats/{metric}/export")
def export_csv(
    metric: Literal["joins", "posts", "comments", "retention", "traffic", "search"],
    db: Db,
    user: Analyst,
    window: Window,
    file_type: Annotated[Literal["csv", "xlsx"] | None, Query(alias="format")] = None,
    ranking: Literal["popular", "rising", "new"] | None = None,
):
    if metric == "search" and (file_type or ranking):
        return search_export.download(
            db, window, user.role, file_type or "csv", ranking or "popular"
        )
    return exports.download(db, window, metric, user.role)
