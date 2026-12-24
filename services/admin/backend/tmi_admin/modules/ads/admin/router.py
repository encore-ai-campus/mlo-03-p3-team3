from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query

from tmi_admin.common.deps import Db
from tmi_admin.core.pagination import DEFAULT_LIMIT, Limit
from tmi_admin.modules.accounts.models import User
from tmi_admin.modules.admin.access import OPERATIONS, staff_only
from tmi_admin.modules.ads.admin import report, service
from tmi_admin.modules.ads.admin.schemas import (
    AdvertiserCreate,
    AdvertiserEdit,
    CampaignCreate,
    CampaignEdit,
    CreativeCreate,
    CreativeEdit,
    GroupCreate,
    GroupEdit,
    Review,
    StateChange,
)
from tmi_admin.modules.analytics.window import Window

router = APIRouter()

# 등록·집행과 심사를 나눈다. 광고관리자는 자기가 등록한 소재를 승인할 수 없다(기획서 §4.12).
AdManager = Annotated[User, Depends(staff_only("admin", "ad_manager"))]
Reviewer = Annotated[User, Depends(staff_only(*OPERATIONS))]
ReportReader = Annotated[User, Depends(staff_only("admin", "ad_manager", "analyst"))]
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


@router.get("/advertisers")
def list_advertisers(
    user: AdManager,
    db: Db,
    limit: Limit = DEFAULT_LIMIT,
    cursor: str | None = None,
    status: Literal["active", "suspended"] | None = None,
) -> dict:
    return service.list_advertisers(db, limit, cursor, status)


@router.post("/advertisers", status_code=201)
def create_advertiser(payload: AdvertiserCreate, user: AdManager, db: Db) -> dict:
    return service.create_advertiser(db, user, payload)


@router.get("/advertisers/{advertiser_id}")
def get_advertiser(advertiser_id: int, user: AdManager, db: Db) -> dict:
    return service.get_advertiser(db, advertiser_id)


@router.patch("/advertisers/{advertiser_id}")
def edit_advertiser(advertiser_id: int, payload: AdvertiserEdit, user: AdManager, db: Db) -> dict:
    return service.edit_advertiser(db, user, advertiser_id, payload)


@router.get("/ad-campaigns")
def list_campaigns(
    user: AdManager,
    db: Db,
    limit: Limit = DEFAULT_LIMIT,
    cursor: str | None = None,
    advertiser_id: Annotated[int | None, Query(gt=0)] = None,
    status: Literal["draft", "active", "paused", "ended"] | None = None,
) -> dict:
    return service.list_campaigns(db, limit, cursor, advertiser_id, status)


@router.post("/ad-campaigns", status_code=201)
def create_campaign(payload: CampaignCreate, user: AdManager, db: Db) -> dict:
    return service.create_campaign(db, user, payload)


@router.get("/ad-campaigns/{campaign_id}")
def get_campaign(campaign_id: int, user: AdManager, db: Db) -> dict:
    return service.get_campaign(db, campaign_id)


@router.patch("/ad-campaigns/{campaign_id}")
def edit_campaign(campaign_id: int, payload: CampaignEdit, user: AdManager, db: Db) -> dict:
    return service.edit_campaign(db, user, campaign_id, payload)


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
    review_status: Literal["pending", "approved", "rejected", "suspended"] | None = None,
) -> dict:
    return service.list_creatives(db, limit, cursor, review_status)


@router.patch("/ad-creatives/{creative_id}")
def edit_creative(creative_id: int, payload: CreativeEdit, user: AdManager, db: Db) -> dict:
    return service.edit_creative(db, user, creative_id, payload)


@router.patch("/ad-creatives/{creative_id}/review")
def review_creative(creative_id: int, payload: Review, user: Reviewer, db: Db) -> dict:
    return service.review(db, user, creative_id, payload)
