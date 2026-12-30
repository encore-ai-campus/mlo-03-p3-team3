from typing import Annotated

from fastapi import APIRouter, Path, Query

from tmi_admin.common.deps import Db
from tmi_admin.core.pagination import DEFAULT_LIMIT, Limit, PageNumber
from tmi_admin.modules.admin.access import Operator
from tmi_admin.modules.search import service
from tmi_admin.modules.search.schemas import KeywordReview, ReviewStatus

router = APIRouter(prefix="/search-keywords")


@router.get("")
def list_keywords(
    db: Db,
    user: Operator,
    limit: Limit = DEFAULT_LIMIT,
    cursor: str | None = None,
    page: PageNumber = None,
    q: Annotated[str, Query(max_length=80)] = "",
    status: ReviewStatus | None = None,
) -> dict:
    return service.keywords(db, limit, cursor, q, status, page)


@router.patch("/{keyword_id}")
def review_keyword(
    keyword_id: Annotated[int, Path(gt=0, lt=2**64)],
    payload: KeywordReview,
    db: Db,
    user: Operator,
) -> dict:
    return service.review(db, user, keyword_id, payload)
