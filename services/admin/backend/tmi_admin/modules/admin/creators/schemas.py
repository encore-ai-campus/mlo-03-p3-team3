"""작성자 주간 지표와 심사 요청·응답 계약."""

import re
from datetime import date, datetime, timedelta, timezone
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
)

from tmi_admin.core.errors import AppError, not_found

KST = timezone(timedelta(hours=9))
MAX_ID = 2**64 - 1
WEEK_PATTERN = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
ID_PATTERN = r"^[1-9][0-9]{0,19}$"
KEY_PATTERN = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}")
CreatorSort = Literal["consistency", "engagement_change", "follower_net"]
Decision = Literal["approved", "held"]


def invalid_request():
    return AppError(422, "INVALID_CREATOR_REQUEST", "계정 성장 분석 요청 값이 올바르지 않습니다.")


def id_value(value: str | None) -> int | None:
    if value is None:
        return None
    if not re.fullmatch(ID_PATTERN, value) or int(value) > MAX_ID:
        raise ValueError("Invalid ID")
    return int(value)


IdInput = Annotated[str, StringConstraints(strict=True, max_length=20, pattern=ID_PATTERN)]


def latest_closed_week() -> date:
    today = datetime.now(KST).date()
    return today - timedelta(days=today.weekday() + 7)


def open_week() -> date:
    """아직 끝나지 않은 이번 주의 월요일. 게시된 잠정 주(손 실행 미리 보기)가 있을 때만 고른다."""
    return latest_closed_week() + timedelta(weeks=1)


def oldest_week() -> date:
    # 최신 마감 주의 시작은 오늘로부터 7~13일 전이다. 실제 KST 오늘로 보존 경계를 계산한다.
    threshold = datetime.now(KST).date() - timedelta(days=365 + 7)
    monday = threshold + timedelta(days=7 - threshold.weekday())
    return monday


def parse_week(value: str) -> date:
    if not isinstance(value, str) or not WEEK_PATTERN.fullmatch(value):
        raise ValueError("Invalid week")
    result = date.fromisoformat(value)
    # 이번 주는 형식만 받고, 게시된 잠정 주인지는 라우터가 DB로 확인한다(service.require_week).
    if result.weekday() or result > open_week():
        raise ValueError("Invalid week")
    return result


WeekInput = Annotated[date, BeforeValidator(parse_week)]


def requested_week(value: date | None, latest: date) -> date:
    week = latest if value is None else value
    if week < oldest_week():
        raise not_found()
    return week


def normalize_note(value: object) -> object:
    if isinstance(value, str):
        return value.strip() or None
    return value


Note = Annotated[str | None, StringConstraints(max_length=500), BeforeValidator(normalize_note)]


class ReviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    week_start: WeekInput
    decision: Decision
    note: Note = None
    expected_publication_id: IdInput
    expected_review_id: IdInput | None

    @model_validator(mode="after")
    def validate_review(self):
        id_value(self.expected_publication_id)
        id_value(self.expected_review_id)
        if self.decision == "held" and self.note is None:
            raise ValueError("A held review requires a note")
        return self


class QualityCheck(BaseModel):
    check_id: str
    severity: Literal["warning"]
    status: Literal["fail", "error"]


class QualityWarning(BaseModel):
    checks: list[QualityCheck]


class WeekPublication(BaseModel):
    week_start: date
    publication_state: Literal["unpublished", "provisional", "final"]
    is_final: bool | None
    publication_id: str | None
    metric_version: str | None
    computed_at: str | None
    quality_warning: QualityWarning | None


class AuthorDisplay(BaseModel):
    author_id: str
    author_handle: str | None
    author_nickname: str | None


class CreatorMetrics(BaseModel):
    post_count: int
    hidden_post_count: int
    received_exposure_count: int
    received_view_count: int
    viewer_count: int
    received_like_count: int
    received_bookmark_count: int
    received_comment_count: int
    received_follow_count: int
    follower_count: int | None
    lost_follower_count: int | None
    follower_net: int | None
    engagement_rate: str | None
    engagement_change_ratio: str | None
    engagement_up_streak_weeks: int
    active_week_count_8w: int
    history_week_count: int
    sanction_count: int | None
    is_suspended: bool | None
    is_virtual: bool | None


class CreatorWeekResponse(AuthorDisplay, CreatorMetrics):
    week_start: date
    publication_id: str
    is_final: bool
    metric_version: str
    computed_at: str
    latest_review_id: str | None
    review_state: Literal["unreviewed", "approved", "held", "stale"]


class AppliedFilters(BaseModel):
    min_active_weeks: int = Field(ge=0, le=8)
    hide_sanctioned: bool


class CreatorSummary(BaseModel):
    author_count: int
    candidate_count: int
    approved_count: int
    held_count: int


class CreatorList(WeekPublication):
    preview_week: date | None  # 마감 전 이번 주에 게시된 잠정 주. 없으면 null
    applied_filters: AppliedFilters
    summary: CreatorSummary | None
    items: list[CreatorWeekResponse]
    next_cursor: str | None


class CreatorDetail(AuthorDisplay):
    from_week: date
    until_week: date
    publications: list[WeekPublication]
    weeks: list[CreatorWeekResponse]


class ReviewResponse(BaseModel):
    id: str
    author_id: str
    week_start: date
    decision: Decision
    note: str | None
    reviewer_id: str | None
    reviewer_label: str | None
    publication_id: str
    metric_version: str
    metric_computed_at: str
    created_at: str
    is_current: bool


class ReviewList(BaseModel):
    items: list[ReviewResponse]
    next_cursor: str | None
