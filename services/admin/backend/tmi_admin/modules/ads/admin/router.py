from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, Query, Response
from fastapi.responses import StreamingResponse

from tmi_admin.common.deps import Db
from tmi_admin.core.pagination import DEFAULT_LIMIT, Limit, PageNumber
from tmi_admin.modules.accounts.models import User
from tmi_admin.modules.admin.access import OPERATIONS, staff_only
from tmi_admin.modules.ads.admin import billing, health, mart, report, service
from tmi_admin.modules.ads.admin.schemas import (
    Adjustment,
    AdvertiserAccount,
    AdvertiserCreate,
    AdvertiserEdit,
    CampaignCreate,
    CampaignEdit,
    CampaignReview,
    CreativeCreate,
    CreativeEdit,
    GroupCreate,
    GroupEdit,
    Reason,
    Review,
    StateChange,
)
from tmi_admin.modules.analytics.window import Window

router = APIRouter()

# 등록·집행과 심사를 나눈다. 광고관리자는 자기가 등록한 소재를 승인할 수 없다(기획서 §4.12).
AdManager = Annotated[User, Depends(staff_only("admin", "ad_manager"))]
Reviewer = Annotated[User, Depends(staff_only(*OPERATIONS))]
ReportReader = Annotated[User, Depends(staff_only("admin", "ad_manager", "analyst"))]
# 심사하려면 캠페인도 봐야 하므로 조회는 운영자에게도 연다.
AdStaff = Annotated[User, Depends(staff_only(*OPERATIONS, "ad_manager"))]
AdAdmin = Annotated[User, Depends(staff_only("admin"))]
Page = Annotated[int, Query(ge=1, le=100_000)]
Size = Annotated[int, Query(ge=1, le=100)]
RowId = Annotated[int | None, Query(gt=0)]


@router.get("/ads/reports")
def read_report(
    user: ReportReader, db: Db, window: Window, level: report.Level = "campaign", id: RowId = None
) -> dict:
    """광고 성과. 기간은 한국 시간 하루 단위로 31일까지다."""
    return report.report(db, window, level, id)


@router.get("/ads/reports/export")
def export_report(
    user: AdManager, db: Db, window: Window, level: report.Level = "campaign", id: RowId = None
):
    return report.download(db, window, level, id)


@router.get("/ads/dashboard")
def dashboard(user: AdStaff, db: Db, days: Annotated[int, Query(ge=1, le=90)] = 7) -> dict:
    return billing.dashboard(db, days)


@router.get("/ads/reports/mart")
def mart_report(
    user: ReportReader,
    db: Db,
    window: Window,
    level: report.Level = "campaign",
    audience: mart.Audience = "real",
    parent_id: RowId = None,
) -> dict:
    return mart.read(db, *report._days(window.start, window.end), level, audience, parent_id)


@router.get("/ads/health")
def ad_health(user: ReportReader, db: Db, window: Window) -> dict:
    return health.history(db, *report._days(window.start, window.end))


@router.get("/ads/review-queue")
def review_queue(
    user: AdStaff,
    db: Db,
    type: Literal["CAMPAIGN", "CREATIVE"] | None = None,
    page: Page = 1,
    size: Size = 20,
) -> dict:
    return service.review_queue(db, type, page, size)


@router.get("/ads/policies")
def policies(user: AdStaff, db: Db) -> dict:
    """지금 적용 중인 클릭 단가와 심사 기준."""
    return service.policy_data(db)


@router.get("/ads/billing/summary")
def billing_summary(user: AdManager, db: Db) -> dict:
    return billing.summary(db)


@router.get("/ads/billing/transactions")
def billing_transactions(
    user: AdManager,
    db: Db,
    first: Annotated[date | None, Query(alias="from")] = None,
    to: date | None = None,
    type: billing.Kind | None = None,
    advertiser_id: RowId = None,
    campaign_id: RowId = None,
    page: Page = 1,
    size: Size = 20,
) -> dict:
    return billing.transactions(db, first, to, type, advertiser_id, campaign_id, page, size)


@router.get(
    "/ads/billing/transactions/export",
    response_class=StreamingResponse,
    responses={200: {"content": {"text/csv": {"schema": {"type": "string"}}}}},
)
def export_billing_transactions(
    user: AdManager,
    db: Db,
    first: Annotated[date | None, Query(alias="from")] = None,
    to: date | None = None,
    type: billing.Kind | None = None,
    advertiser_id: RowId = None,
    campaign_id: RowId = None,
) -> StreamingResponse:
    """거래 내역 전체를 필터에 맞춰 CSV로 내려받는다."""
    return billing.download(db, first, to, type, advertiser_id, campaign_id)


@router.post("/ads/billing/adjustments", status_code=201)
def adjust(
    payload: Adjustment,
    user: AdAdmin,
    db: Db,
    key: Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=64)],
) -> dict:
    """가상 크레딧 지급과 과금 취소. 같은 키로 다시 보내면 처음 결과를 준다."""
    return billing.adjust(db, user, payload, key)


@router.get("/advertisers")
def list_advertisers(
    user: AdManager,
    db: Db,
    limit: Limit = DEFAULT_LIMIT,
    cursor: str | None = None,
    page: PageNumber = None,
    status: Literal["active", "suspended"] | None = None,
    q: Annotated[str | None, Query(max_length=80)] = None,
) -> dict:
    return service.list_advertisers(db, limit, cursor, status, q, page)


@router.post("/advertisers", status_code=201)
def create_advertiser(payload: AdvertiserCreate, user: AdManager, db: Db) -> dict:
    return service.create_advertiser(db, user, payload)


@router.post("/advertisers/accounts", status_code=201)
def open_advertiser_account(
    payload: AdvertiserAccount, user: AdAdmin, db: Db, response: Response
) -> dict:
    """임시 비밀번호는 이 응답에서 한 번만 준다."""
    response.headers["Cache-Control"] = "no-store"
    return service.open_advertiser_account(db, user, payload)


@router.get("/advertisers/{advertiser_id}")
def get_advertiser(advertiser_id: int, user: AdManager, db: Db) -> dict:
    return service.get_advertiser(db, advertiser_id)


@router.patch("/advertisers/{advertiser_id}")
def edit_advertiser(advertiser_id: int, payload: AdvertiserEdit, user: AdManager, db: Db) -> dict:
    return service.edit_advertiser(db, user, advertiser_id, payload)


@router.post("/advertisers/{advertiser_id}/suspend")
def suspend_advertiser(advertiser_id: int, payload: Reason, user: AdManager, db: Db) -> dict:
    return service.suspend_advertiser(db, user, advertiser_id, payload.reason, stop=True)


@router.post("/advertisers/{advertiser_id}/restore")
def restore_advertiser(advertiser_id: int, payload: Reason, user: AdManager, db: Db) -> dict:
    return service.suspend_advertiser(db, user, advertiser_id, payload.reason, stop=False)


@router.get("/ad-campaigns")
def list_campaigns(
    user: AdStaff,
    db: Db,
    limit: Limit = DEFAULT_LIMIT,
    cursor: str | None = None,
    page: PageNumber = None,
    advertiser_id: Annotated[int | None, Query(gt=0)] = None,
    status: Literal["draft", "active", "paused", "ended"] | None = None,
    review_status: Literal["draft", "pending", "approved", "rejected"] | None = None,
) -> dict:
    return service.list_campaigns(db, limit, cursor, advertiser_id, status, review_status, page)


@router.post("/ad-campaigns", status_code=201)
def create_campaign(payload: CampaignCreate, user: AdManager, db: Db) -> dict:
    return service.create_campaign(db, user, payload)


@router.get("/ad-campaigns/{campaign_id}")
def get_campaign(campaign_id: int, user: AdStaff, db: Db) -> dict:
    return service.get_campaign(db, campaign_id)


@router.patch("/ad-campaigns/{campaign_id}")
def edit_campaign(campaign_id: int, payload: CampaignEdit, user: AdManager, db: Db) -> dict:
    return service.edit_campaign(db, user, campaign_id, payload)


@router.patch("/ad-campaigns/{campaign_id}/review")
def review_campaign(campaign_id: int, payload: CampaignReview, user: Reviewer, db: Db) -> dict:
    return service.review_campaign(db, user, campaign_id, payload)


# 아래 두 주소는 /{campaign_id}/{step}보다 먼저 있어야 한다.
@router.post("/ad-campaigns/{campaign_id}/suspend")
def suspend_campaign(campaign_id: int, payload: Reason, user: AdStaff, db: Db) -> dict:
    return service.suspend_campaign(db, user, campaign_id, payload.reason, stop=True)


@router.post("/ad-campaigns/{campaign_id}/restore")
def restore_campaign(campaign_id: int, payload: Reason, user: AdStaff, db: Db) -> dict:
    return service.suspend_campaign(db, user, campaign_id, payload.reason, stop=False)


@router.get("/ad-campaigns/{campaign_id}/groups")
def list_groups(campaign_id: int, user: AdStaff, db: Db) -> dict:
    return service.list_groups(db, campaign_id)


@router.post("/ad-campaigns/{campaign_id}/groups", status_code=201)
def create_group(campaign_id: int, payload: GroupCreate, user: AdManager, db: Db) -> dict:
    return service.create_group(db, user, campaign_id, payload)


@router.post("/ad-campaigns/{campaign_id}/{step}")
def change_state(
    campaign_id: int,
    step: Literal["submit", "pause", "resume", "end"],
    user: AdManager,
    db: Db,
    payload: StateChange | None = None,
) -> dict:
    return service.change_state(db, user, campaign_id, step, payload.reason if payload else "")


@router.patch("/ad-groups/{group_id}")
def edit_group(group_id: int, payload: GroupEdit, user: AdManager, db: Db) -> dict:
    return service.edit_group(db, user, group_id, payload)


@router.post("/ad-groups/{group_id}/creatives", status_code=201)
def create_creative(group_id: int, payload: CreativeCreate, user: AdManager, db: Db) -> dict:
    return service.create_creative(db, user, group_id, payload)


@router.get("/ad-creatives")
def list_creatives(
    user: Reviewer,
    db: Db,
    limit: Limit = DEFAULT_LIMIT,
    cursor: str | None = None,
    page: PageNumber = None,
    review_status: Literal["pending", "approved", "rejected", "suspended"] | None = None,
) -> dict:
    return service.list_creatives(db, limit, cursor, review_status, page)


@router.get("/ad-creatives/{creative_id}")
def get_creative(creative_id: int, user: AdStaff, db: Db) -> dict:
    return service.get_creative(db, creative_id)


@router.patch("/ad-creatives/{creative_id}")
def edit_creative(creative_id: int, payload: CreativeEdit, user: AdManager, db: Db) -> dict:
    return service.edit_creative(db, user, creative_id, payload)


@router.get("/ad-creatives/{creative_id}/related-reports")
def related_reports(creative_id: int, user: Reviewer, db: Db) -> dict:
    return service.related_reports(db, creative_id)


@router.patch("/ad-creatives/{creative_id}/review")
def review_creative(creative_id: int, payload: Review, user: Reviewer, db: Db) -> dict:
    return service.review(db, user, creative_id, payload)
