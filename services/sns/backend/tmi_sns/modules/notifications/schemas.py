from pydantic import BaseModel, ConfigDict, Field, model_validator

from tmi_sns.common.schemas import UserSummary, UtcTimestamp


class NotificationItem(BaseModel):
    id: int
    type: str
    actor: UserSummary | None
    target_type: str
    target_id: int
    group_count: int
    read: bool
    created_at: UtcTimestamp


class NotificationPage(BaseModel):
    items: list[NotificationItem]
    next_cursor: str | None
    unread_count: int


class MarkRead(BaseModel):
    """`{ "ids": [...] }` 또는 `{ "all": true }` 중 하나."""

    model_config = ConfigDict(extra="forbid")

    ids: list[int] = Field(default_factory=list, max_length=100)
    all: bool = False

    @model_validator(mode="after")
    def one_of(self):
        if self.all == bool(self.ids):
            raise ValueError("ids와 all 중 하나만 보내 주세요.")
        return self


class NotificationSettings(BaseModel):
    """종류별 켜짐 여부. PUT은 바꿀 종류만 보내도 된다."""

    model_config = ConfigDict(extra="forbid")

    comment: bool | None = None
    mention: bool | None = None
    like: bool | None = None
    follow: bool | None = None
    invite: bool | None = None
