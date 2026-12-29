from fastapi import APIRouter, status

from tmi_sns.common.deps import CurrentUser, Db
from tmi_sns.common.ratelimit import limiter
from tmi_sns.core.pagination import DEFAULT_LIMIT, Limit
from tmi_sns.modules.moderation import service
from tmi_sns.modules.moderation.schemas import (
    AppealCreate,
    AppealPage,
    AppealResponse,
    MyActionPage,
    MyReportPage,
    ReportCreate,
    ReportCreated,
)

# 신고·이의제기는 정지 회원에게도 허용한다(안전 센터에서 이의제기할 수 있어야 한다, U19).
router = APIRouter(prefix="/api", tags=["moderation"])

# 신고: 회원별 1시간에 20건 (API 공통 규칙 §1.6)
REPORT_LIMIT = 20
REPORT_WINDOW = 3600


@router.post("/reports", response_model=ReportCreated, status_code=status.HTTP_201_CREATED)
def create_report(payload: ReportCreate, user: CurrentUser, db: Db) -> ReportCreated:
    limiter.consume(f"report:{user.id}", REPORT_LIMIT, REPORT_WINDOW)
    report = service.create_report(db, user, payload)
    return ReportCreated(id=report.id, status=report.status, created_at=report.created_at)


@router.get("/me/reports", response_model=MyReportPage)
def list_my_reports(
    user: CurrentUser, db: Db, limit: Limit = DEFAULT_LIMIT, cursor: str | None = None
) -> MyReportPage:
    return service.my_reports(db, user, limit, cursor)


@router.get("/me/moderation", response_model=MyActionPage)
def list_my_actions(
    user: CurrentUser, db: Db, limit: Limit = DEFAULT_LIMIT, cursor: str | None = None
) -> MyActionPage:
    return service.my_actions(db, user, limit, cursor)


@router.post("/appeals", response_model=AppealResponse, status_code=status.HTTP_201_CREATED)
def create_appeal(payload: AppealCreate, user: CurrentUser, db: Db) -> AppealResponse:
    return service.to_appeal(service.create_appeal(db, user, payload.action_id, payload.reason))


@router.get("/me/appeals", response_model=AppealPage)
def list_my_appeals(
    user: CurrentUser, db: Db, limit: Limit = DEFAULT_LIMIT, cursor: str | None = None
) -> AppealPage:
    return service.my_appeals(db, user, limit, cursor)
