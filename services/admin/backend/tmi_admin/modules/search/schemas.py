from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

ReviewStatus = Literal["pending", "approved", "rejected", "excluded"]


class KeywordReview(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    review_status: ReviewStatus
    expected_status: ReviewStatus
    expected_reviewed_at: str | None = Field(pattern=r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}Z$")
    reason: str = Field(min_length=1, max_length=500)
