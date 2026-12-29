from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class TopicReview(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    review_status: Literal["approved", "held"]
    expected_status: Literal["pending", "approved", "held", "rejected"]
    expected_reviewed_at: str | None = Field(pattern=r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}Z$")
    expected_computed_at: str = Field(pattern=r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}Z$")
    reason: str = Field(min_length=1, max_length=500)
