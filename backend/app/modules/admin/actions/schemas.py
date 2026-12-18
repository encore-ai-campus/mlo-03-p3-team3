from datetime import UTC, datetime
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator


class ActionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    target_type: Literal["user", "post", "incident"]
    incident_id: int | None = Field(default=None, gt=0)
    target_id: int = Field(gt=0)
    action_type: Literal["suspend", "unsuspend", "hide", "restore", "dismiss"]
    reason: str = Field(min_length=1, max_length=500)
    expires_at: datetime | None = None

    @model_validator(mode="after")
    def validate_action(self) -> Self:
        targets = {
            "suspend": "user",
            "unsuspend": "user",
            "hide": "post",
            "restore": "post",
            "dismiss": "incident",
        }
        if targets[self.action_type] != self.target_type:
            raise ValueError("조치와 대상이 일치하지 않습니다.")
        if self.action_type == "dismiss" and self.incident_id != self.target_id:
            raise ValueError("기각할 사건을 지정하세요.")
        if self.incident_id is not None and self.action_type not in ("hide", "dismiss"):
            raise ValueError("게시글 신고는 숨김 또는 기각으로 종결하세요.")
        if self.action_type == "suspend":
            if not self.expires_at or not self.expires_at.tzinfo:
                raise ValueError("시간대를 포함한 정지 만료 시각이 필요합니다.")
            self.expires_at = self.expires_at.astimezone(UTC).replace(tzinfo=None)
            self.expires_at = self.expires_at.replace(
                microsecond=self.expires_at.microsecond // 1000 * 1000
            )
        elif self.expires_at:
            raise ValueError("정지에만 만료 시각을 지정하세요.")
        return self
