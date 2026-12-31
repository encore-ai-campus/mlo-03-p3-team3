from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from tmi_sns.common.schemas import UtcTimestamp
from tmi_sns.modules.posts.schemas import PostPage


class AdLanding(BaseModel):
    type: Literal["profile", "post", "url"]
    handle: str
    # 광고주 계정의 프로필 사진. 없으면 null
    avatar_url: str | None = None
    post_id: int | None = None
    # type이 url일 때 여는 외부 주소(https)
    url: str | None = None
    # type이 url일 때 버튼 글자를 고르는 유형
    link_type: Literal["site", "shop", "recruit", "event"] | None = None


class AdCreativeView(BaseModel):
    id: int
    headline: str
    body: str
    image_url: str | None
    landing: AdLanding


class AdReactions(BaseModel):
    """좋아요·댓글·저장을 하는 글. 게시물 광고는 그 게시물, 나머지는 광고용 글이다."""

    id: int
    like_count: int
    comment_count: int
    liked_by_me: bool
    bookmarked_by_me: bool


class AdSlot(BaseModel):
    # 화면에서 광고가 놓일 칸 번호(1부터). 5면 네 번째 글 다음이다.
    slot_index: int
    impression_token: str
    creative: AdCreativeView
    # 글을 준비하지 못하면 null이고, 화면은 반응 버튼을 숨긴다.
    post: AdReactions | None = None
    label: Literal["광고"] = "광고"


class FeedPage(PostPage):
    """items는 그대로 두고 광고만 따로 준다. 광고를 모르는 화면은 ads를 무시하면 된다."""

    ads: list[AdSlot] = []
    # 추천 목록의 번호. 화면이 노출(post.exposed)에 담아 추천한 이유와 잇는다.
    feed_request_id: UUID | None = None


class AdReason(BaseModel):
    reason: Literal["interest", "general", "context"]
    # 관심 태그로 고른 광고일 때 그 태그
    tag: str | None
    message: str


class PromotionCreate(BaseModel):
    """나이·성별·위치·금액은 받지 않는다. 보내면 422다."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    post_id: Annotated[int, Field(gt=0)]
    headline: Annotated[str, Field(min_length=1, max_length=40)]
    body: Annotated[str, Field(min_length=1, max_length=200)]
    # interest면 게시물의 태그에 관심을 보인 회원에게만 보낸다.
    audience: Literal["all", "interest"] = "all"
    days: Annotated[int, Field(ge=1, le=30)]


class Promotion(BaseModel):
    id: int
    # 프로필로 연결한 광고는 게시물이 없다.
    post_id: int | None
    headline: str
    body: str
    image_url: str | None
    state: Literal["in_review", "rejected", "ready", "active", "paused", "ended"]
    review_note: str | None
    days: int
    created_at: UtcTimestamp


class PromotionList(BaseModel):
    items: list[Promotion]
