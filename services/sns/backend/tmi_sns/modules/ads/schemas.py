from typing import Literal

from pydantic import BaseModel

from tmi_sns.modules.posts.schemas import PostPage


class AdLanding(BaseModel):
    type: Literal["profile", "post"]
    handle: str
    post_id: int | None = None


class AdCreativeView(BaseModel):
    id: int
    headline: str
    body: str
    image_url: str | None
    landing: AdLanding


class AdSlot(BaseModel):
    # 화면에서 광고가 놓일 칸 번호(1부터). 5면 네 번째 글 다음이다.
    slot_index: int
    impression_token: str
    creative: AdCreativeView
    label: Literal["광고"] = "광고"


class FeedPage(PostPage):
    """items는 그대로 두고 광고만 따로 준다. 광고를 모르는 화면은 ads를 무시하면 된다."""

    ads: list[AdSlot] = []


class AdReason(BaseModel):
    reason: Literal["interest", "general"]
    # 관심 태그로 고른 광고일 때 그 태그
    tag: str | None
    message: str
