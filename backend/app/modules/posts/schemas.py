from typing import Annotated

from pydantic import BaseModel, ConfigDict, StringConstraints, with_config
from typing_extensions import TypedDict

PostTitle = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
PostContent = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)
]


class PostCreate(BaseModel):
    title: PostTitle
    content: PostContent


@with_config(ConfigDict(extra="forbid"))
class PostUpdate(TypedDict, total=False):
    title: PostTitle
    content: PostContent


class PostResponse(BaseModel):
    id: int
    title: str
    content: str


class PostCreated(PostResponse):
    pass
