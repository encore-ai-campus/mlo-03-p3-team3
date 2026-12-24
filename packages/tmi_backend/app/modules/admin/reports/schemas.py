from typing import Literal

from pydantic import BaseModel, ConfigDict


class Assignment(BaseModel):
    model_config = ConfigDict(extra="forbid")
    assignee: Literal["me"]
    status: Literal["in_review"]
