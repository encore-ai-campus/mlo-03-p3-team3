from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class Decision(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    status: Literal["upheld", "reversed"]
    decision_note: str = Field(min_length=1, max_length=500)
