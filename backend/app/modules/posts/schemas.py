from typing import Annotated

from pydantic import BaseModel, ConfigDict, StringConstraints, with_config
from typing_extensions import TypedDict

from app.common.schemas import UserSummary, UtcTimestamp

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
    """구버전 프론트가 쓰는 필드(id·title·content)는 지우거나 이름을 바꾸지 않는다(Blue/Green)."""

    id: int
    title: str
    content: str


class PostDetail(PostResponse):
    """API 공통 스키마 §2 PostDetail. tags·media는 해시태그·미디어 기능에서 채운다."""

    author: UserSummary | None
    tags: list[str] = []
    media: list[dict] = []
    like_count: int
    comment_count: int
    liked_by_me: bool = False
    is_mine: bool
    status: str
    created_at: UtcTimestamp
    updated_at: UtcTimestamp


class PostCreated(PostDetail):
    # 콘텐츠 탐지 연결 전에는 항상 빈 배열(API 사용자 §2 POST /api/posts)
    warnings: list[dict] = []


class PostSummary(BaseModel):
    id: int
    title: str
    excerpt: str
    author: UserSummary | None
    tags: list[str] = []
    thumbnail_url: str | None = None
    like_count: int
    comment_count: int
    liked_by_me: bool = False
    created_at: UtcTimestamp
    updated_at: UtcTimestamp


class PostPage(BaseModel):
    items: list[PostSummary]
    next_cursor: str | None
