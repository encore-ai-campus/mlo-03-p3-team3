from typing import Annotated

from pydantic import BaseModel, StringConstraints


class PostCreate(BaseModel):
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
    content: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]


class PostCreated(BaseModel):
    id: int
    title: str
    content: str
