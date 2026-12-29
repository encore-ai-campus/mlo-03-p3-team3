from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, StringConstraints, model_validator

from tmi_sns.common.schemas import UtcTimestamp

ReasonCode = Literal["spam", "abuse", "hate", "sexual", "privacy", "etc"]


class ReportCreate(BaseModel):
    """post·comment는 target_id, user는 target_handle로 대상을 지정한다.

    API 경로에서 회원은 handle로 식별하므로 회원 신고도 handle을 받는다.
    """

    model_config = ConfigDict(extra="forbid")

    target_type: Literal["post", "comment", "user"]
    target_id: int | None = None
    target_handle: str | None = None
    reason_code: ReasonCode
    detail: Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)] = ""

    @model_validator(mode="after")
    def check_target(self) -> "ReportCreate":
        if self.target_type == "user" and not self.target_handle:
            raise ValueError("회원 신고는 target_handle이 필요합니다.")
        if self.target_type != "user" and self.target_id is None:
            raise ValueError("게시물·댓글 신고는 target_id가 필요합니다.")
        return self


class ReportCreated(BaseModel):
    id: int
    status: str
    created_at: UtcTimestamp


class MyReport(BaseModel):
    id: int
    target_type: str
    target_id: int
    reason_code: str
    status: str
    created_at: UtcTimestamp
    resolved_at: UtcTimestamp | None


class MyReportPage(BaseModel):
    items: list[MyReport]
    next_cursor: str | None


class MyAction(BaseModel):
    """나에게 적용된 조치. 신고자·처리자 신원은 넣지 않는다."""

    action_id: int
    action_type: str
    target_type: str
    target_id: int
    reason: str
    expires_at: UtcTimestamp | None
    created_at: UtcTimestamp
    appealable: bool
    appeal_status: str | None


class MyActionPage(BaseModel):
    items: list[MyAction]
    next_cursor: str | None


class AppealCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action_id: int
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]


class AppealResponse(BaseModel):
    id: int
    action_id: int
    status: str
    decision_note: str | None = None
    created_at: UtcTimestamp
    decided_at: UtcTimestamp | None = None


class AppealPage(BaseModel):
    items: list[AppealResponse]
    next_cursor: str | None
