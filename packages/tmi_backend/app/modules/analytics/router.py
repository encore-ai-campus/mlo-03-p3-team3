from typing import Annotated, Literal

from fastapi import APIRouter, Query

from app.common.deps import Db
from app.modules.admin.access import Analyst, Staff
from app.modules.analytics import (
    content,
    dashboard,
    exports,
    interest,
    keywords,
    members,
    retention,
)
from app.modules.analytics.repository import freshness
from app.modules.analytics.service import overview, trend
from app.modules.analytics.window import Window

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


@router.get("/keywords")
def console_keywords(db: Db, user: Analyst, window: Window) -> dict:
    return keywords.report(db, window, user.role)


@router.get("/retention")
def console_retention(db: Db, user: Analyst, window: Window) -> dict:
    return retention.report(db, window, user.role)


@router.get("/stats/{metric}/export")
def export_csv(
    metric: Literal["joins", "posts", "comments", "retention", "traffic", "search"],
    db: Db,
    user: Analyst,
    window: Window,
):
    return exports.download(db, window, metric, user.role)
