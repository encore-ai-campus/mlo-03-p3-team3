from typing import Annotated, Literal

from fastapi import APIRouter, Query

from tmi_sns.common.deps import Db, OptionalUser
from tmi_sns.core.pagination import DEFAULT_LIMIT, Limit
from tmi_sns.modules.ads.schemas import FeedPage
from tmi_sns.modules.ads.serving import feed_ads
from tmi_sns.modules.feed import recommend, service
from tmi_sns.modules.posts.schemas import NewCount

router = APIRouter(prefix="/api/feed", tags=["feed"])

Tab = Literal["latest", "following"]
FeedTab = Literal["latest", "following", "recommended"]


@router.get("", response_model=FeedPage)
def read_feed(
    viewer: OptionalUser,
    db: Db,
    tab: FeedTab = "latest",
    limit: Limit = DEFAULT_LIMIT,
    cursor: str | None = None,
    ads: bool = False,
) -> FeedPage:
    """latest·recommended는 비회원도, following은 회원만 볼 수 있다.

    광고는 그릴 수 있는 화면이 ads=true로 요청할 때만 넣는다. 넣는 순간 노출 수와 예산을 쓴다.
    """
    served = None
    if tab == "recommended":
        page, served = recommend.recommended(db, viewer, limit, cursor)
    else:
        page = service.feed(db, tab, viewer, limit, cursor)
    slots = feed_ads(db, viewer, page.items) if ads else []
    if served:
        recommend.log_served(db, served)
    return FeedPage(
        items=page.items,
        next_cursor=page.next_cursor,
        ads=slots,
        feed_request_id=served["feed_request_id"] if served else None,
    )


@router.get("/new-count", response_model=NewCount)
def read_new_count(
    viewer: OptionalUser,
    db: Db,
    since_id: Annotated[int, Query(ge=0)],
    tab: Tab = "latest",
) -> NewCount:
    """새 글 배너용 숫자(최대 99)."""
    return NewCount(count=service.new_count(db, tab, viewer, since_id))
