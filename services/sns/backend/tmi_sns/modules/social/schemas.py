from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, with_config
from typing_extensions import TypedDict

from tmi_sns.common.schemas import UserSummary, UtcTimestamp
from tmi_sns.modules.accounts.schemas import PublicBusiness

Nickname = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=30)]
Bio = Annotated[str, StringConstraints(strip_whitespace=True, max_length=160)]


@with_config(ConfigDict(extra="forbid"))
class ProfileUpdate(TypedDict, total=False):
    nickname: Nickname
    bio: Bio
    avatar_media_id: Annotated[int, Field(gt=0, strict=True)] | None


class ProfileResponse(BaseModel):
    handle: str
    nickname: str
    bio: str
    avatar_url: str | None = None
    avatar_detail_url: str | None = None
    post_count: int
    follower_count: int
    following_count: int
    followed_by_me: bool
    blocked_by_me: bool
    # 개인 계정이면 null
    business: PublicBusiness | None = None
    created_at: UtcTimestamp


class UserPage(BaseModel):
    items: list[UserSummary]
    next_cursor: str | None
