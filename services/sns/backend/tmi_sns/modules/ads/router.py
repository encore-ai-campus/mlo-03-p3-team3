from typing import Annotated

from fastapi import APIRouter, Query, status

from tmi_sns.common.deps import CurrentUser, Db
from tmi_sns.modules.ads import serving
from tmi_sns.modules.ads.schemas import AdReason

router = APIRouter(prefix="/api/ads", tags=["ads"])


@router.put("/{creative_id}/hide", status_code=status.HTTP_204_NO_CONTENT)
def hide_ad(creative_id: int, user: CurrentUser, db: Db) -> None:
    serving.hide(db, user, creative_id)


@router.get("/why", response_model=AdReason)
def why_ad(
    user: CurrentUser, db: Db, token: Annotated[str, Query(min_length=1, max_length=600)]
) -> AdReason:
    """이 광고가 보이는 이유. 광고를 받은 회원만 볼 수 있다."""
    return serving.why(db, user, token)
