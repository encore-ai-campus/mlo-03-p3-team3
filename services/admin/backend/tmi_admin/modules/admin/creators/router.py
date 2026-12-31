"""관리자 작성자 성장 API."""

from collections.abc import Callable
from typing import Annotated, Literal

from fastapi import APIRouter, Header, Path, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute

from tmi_admin.common.deps import Db
from tmi_admin.core.config import settings
from tmi_admin.core.errors import not_found
from tmi_admin.core.pagination import DEFAULT_LIMIT, Limit
from tmi_admin.modules.admin.access import Operator, Staff
from tmi_admin.modules.admin.creators import service
from tmi_admin.modules.admin.creators.schemas import (
    ID_PATTERN,
    KEY_PATTERN,
    CreatorDetail,
    CreatorList,
    CreatorSort,
    ReviewList,
    ReviewRequest,
    ReviewResponse,
    WeekInput,
    id_value,
    invalid_request,
    latest_closed_week,
    requested_week,
)


class CreatorRoute(APIRoute):
    def get_route_handler(self) -> Callable:
        handle = super().get_route_handler()

        async def checked(request: Request) -> Response:
            try:
                return await handle(request)
            except RequestValidationError:
                raise invalid_request() from None

        return checked


router = APIRouter(prefix="/creators", route_class=CreatorRoute)
AuthorPath = Annotated[str, Path(max_length=20, pattern=ID_PATTERN)]
WeekQuery = Annotated[WeekInput | None, Query()]


def enabled():
    if not settings.creator_growth_enabled:
        raise not_found()


def author_id_value(value: str | None):
    try:
        return id_value(value)
    except ValueError:
        raise invalid_request() from None


@router.get("", response_model=CreatorList)
def get_creators(
    user: Staff,
    db: Db,
    week: WeekQuery = None,
    sort: CreatorSort = "consistency",
    min_active_weeks: Annotated[int | None, Query(ge=0, le=8)] = None,
    hide_sanctioned: Literal["true", "false"] = "false",
    limit: Limit = DEFAULT_LIMIT,
    cursor: str | None = None,
):
    enabled()
    default = settings.creator_min_active_weeks
    minimum = default if min_active_weeks is None else min_active_weeks
    which_week = requested_week(week, latest_closed_week())
    service.start_transaction(db)
    service.require_week(db, which_week)
    return service.list_weeks(
        db, which_week, sort, minimum, hide_sanctioned == "true", limit, cursor
    )


@router.get("/reviews", response_model=ReviewList)
def get_reviews(
    user: Staff,
    db: Db,
    week: WeekQuery = None,
    author_id: Annotated[str | None, Query(max_length=20, pattern=ID_PATTERN)] = None,
    limit: Limit = DEFAULT_LIMIT,
    cursor: str | None = None,
):
    enabled()
    if week is None and author_id is None:
        raise invalid_request()
    target = author_id_value(author_id)
    private = user.role != "analyst"
    service.start_transaction(db)
    service.require_week(db, week)
    return service.list_reviews(db, week, target, limit, cursor, private)


@router.get("/{author_id}", response_model=CreatorDetail)
def get_author(
    author_id: AuthorPath,
    user: Staff,
    db: Db,
    until: WeekQuery = None,
    weeks: Annotated[int, Query(ge=1, le=12)] = 12,
):
    enabled()
    target = author_id_value(author_id)
    end = requested_week(until, latest_closed_week())
    service.start_transaction(db)
    service.require_week(db, end)
    return service.author_detail(db, target, end, weeks)


@router.post(
    "/{author_id}/reviews",
    response_model=ReviewResponse,
    status_code=201,
    responses={200: {"model": ReviewResponse, "description": "기록된 심사 요청의 재시도"}},
)
def post_review(
    author_id: AuthorPath,
    body: ReviewRequest,
    user: Operator,
    db: Db,
    request: Request,
    response: Response,
    idempotency_key: Annotated[str, Header(alias="Idempotency-Key")],
):
    enabled()
    if (
        request.headers.get("content-type", "").partition(";")[0].strip().lower()
        != "application/json"
        or len(request.headers.getlist("idempotency-key")) != 1
        or not KEY_PATTERN.fullmatch(idempotency_key)
    ):
        raise invalid_request()
    target = author_id_value(author_id)
    service.start_transaction(db)
    service.require_week(db, body.week_start)
    result, created = service.submit_review(
        db, user, target, body, idempotency_key, latest_closed_week()
    )
    if not created:
        response.status_code = 200
    return result
