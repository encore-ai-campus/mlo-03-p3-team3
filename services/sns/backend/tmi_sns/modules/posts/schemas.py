from typing import Annotated, Any
from uuid import UUID

from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    StringConstraints,
    with_config,
)
from typing_extensions import TypedDict

from tmi_sns.common.schemas import UserSummary, UtcTimestamp
from tmi_sns.modules.media.schemas import MediaItem, MediaKind

PostTitle = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
PostContent = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)
]
# 태그는 서비스에서 NFKC·소문자로 정규화한다. 여기서는 길이와 개수만 막는다.
TagInput = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=51)]
TagList = Annotated[list[TagInput], Field(max_length=5)]
# 글자색은 화면이 배경 밝기로 정하므로 배경색만 받는다.
BackgroundColor = Annotated[
    str, StringConstraints(pattern=r"^#[0-9a-fA-F]{6}$", to_lower=True, max_length=7)
]
CommentContent = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)
]


def _uuid_or_none(value: Any) -> UUID | None:
    try:
        return UUID(value)
    except (AttributeError, TypeError, ValueError):
        return None


# 반응한 글이 그때 화면에 보이던 노출의 번호. 기록에만 쓰므로 틀려도 반응은 받는다.
ImpressionId = Annotated[UUID | None, BeforeValidator(_uuid_or_none)]


class PostCreate(BaseModel):
    title: PostTitle
    content: PostContent
    tags: TagList = []
    # POST /api/media로 먼저 올린 본인 사진 ID, 화면 순서대로 최대 4개
    media_ids: Annotated[list[int], Field(max_length=4)] = []
    background_color: BackgroundColor | None = None


@with_config(ConfigDict(extra="forbid"))
class PostUpdate(TypedDict, total=False):
    title: PostTitle
    content: PostContent
    tags: TagList
    # null이면 기본색으로 되돌린다.
    background_color: BackgroundColor | None


class PostResponse(BaseModel):
    """구버전 프론트가 쓰는 필드(id·title·content)는 지우거나 이름을 바꾸지 않는다(Blue/Green)."""

    id: int
    title: str
    content: str


class PostDetail(PostResponse):
    """API 공통 스키마 §2 PostDetail. media는 첨부 사진과 영상(sort_order 순)."""

    author: UserSummary | None
    tags: list[str] = []
    media: list[MediaItem] = []
    background_color: str | None = None
    like_count: int
    comment_count: int
    liked_by_me: bool = False
    bookmarked_by_me: bool = False
    reposted_by_me: bool = False
    repost_count: int = 0
    is_mine: bool
    status: str
    is_edited: bool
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
    thumbnail_kind: MediaKind | None = None
    background_color: str | None = None
    like_count: int
    comment_count: int
    liked_by_me: bool = False
    bookmarked_by_me: bool = False
    reposted_by_me: bool = False
    repost_count: int = 0
    # 내가 팔로우한 회원 가운데 가장 최근에 리포스트한 사람. 추천 피드에서만 채운다.
    reposted_by: UserSummary | None = None
    # 작성 글 목록에서 본인에게만 hidden이 보인다. 그 밖의 목록은 항상 active.
    status: str = "active"
    is_edited: bool
    created_at: UtcTimestamp
    updated_at: UtcTimestamp


class PostPage(BaseModel):
    items: list[PostSummary]
    next_cursor: str | None


class CommentCreate(BaseModel):
    content: CommentContent
    # 답글이면 "답글 달기"를 누른 댓글이나 답글의 id
    reply_to_id: Annotated[int, Field(gt=0)] | None = None
    impression_id: ImpressionId = None


class Reaction(BaseModel):
    impression_id: ImpressionId = None


class CommentUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    content: CommentContent


class CommentResponse(BaseModel):
    """삭제·숨김 댓글은 자리만 남긴다: content·author가 null이고 status로 구분한다(API Q-7)."""

    id: int
    status: str
    content: str | None
    author: UserSummary | None
    is_mine: bool
    # 답글이면 원댓글의 id. reply_count는 원댓글에만 센다.
    parent_id: int | None = None
    reply_count: int = 0
    created_at: UtcTimestamp
    updated_at: UtcTimestamp


class CommentPage(BaseModel):
    items: list[CommentResponse]
    next_cursor: str | None


class NewCount(BaseModel):
    count: int
