from fastapi import APIRouter
from pydantic import BaseModel
from sqlalchemy import select

from tmi_advertiser.common.deps import ActiveUser, Db
from tmi_advertiser.core.errors import forbidden
from tmi_advertiser.modules.ads.models import AdCampaign, Advertiser

router = APIRouter(prefix="/api/advertiser", tags=["advertiser"])


class CampaignSummary(BaseModel):
    id: int
    name: str
    status: str


class CampaignList(BaseModel):
    advertiser: str
    items: list[CampaignSummary]


@router.get("/campaigns", response_model=CampaignList)
def campaigns(user: ActiveUser, db: Db) -> CampaignList:
    advertiser = db.scalar(
        select(Advertiser).where(
            Advertiser.profile_user_id == user.id, Advertiser.status == "active"
        )
    )
    if advertiser is None:
        raise forbidden()
    rows = db.scalars(
        select(AdCampaign)
        .where(AdCampaign.advertiser_id == advertiser.id)
        .order_by(AdCampaign.id.desc())
        .limit(50)
    )
    return CampaignList(
        advertiser=advertiser.name,
        items=[CampaignSummary(id=row.id, name=row.name, status=row.status) for row in rows],
    )
