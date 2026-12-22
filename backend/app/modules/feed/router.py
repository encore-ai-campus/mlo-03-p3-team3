from typing import Annotated, Literal

from fastapi import APIRouter, Query

from app.common.deps import Db, OptionalUser
from app.core.pagination import DEFAULT_LIMIT, Limit
from app.modules.feed import recommend, service
from app.modules.posts.schemas import NewCount, PostPage

router = APIRouter(prefix="/api/feed", tags=["feed"])

Tab = Literal["latest", "following"]
FeedTab = Literal["latest", "following", "recommended"]


@router.get("", response_model=PostPage)
def read_feed(
    viewer: OptionalUser,
    db: Db,
    tab: FeedTab = "latest",
    limit: Limit = DEFAULT_LIMIT,
    cursor: str | None = None,
) -> PostPage:
    """latest·recommended는 비회원도, following은 회원만 볼 수 있다."""
    if tab == "recommended":
        return recommend.recommended(db, viewer, limit, cursor)
    return service.feed(db, tab, viewer, limit, cursor)


@router.get("/new-count", response_model=NewCount)
def read_new_count(
    viewer: OptionalUser,
    db: Db,
    since_id: Annotated[int, Query(ge=0)],
    tab: Tab = "latest",
) -> NewCount:
    """새 글 배너용 숫자(최대 99)."""
    return NewCount(count=service.new_count(db, tab, viewer, since_id))
