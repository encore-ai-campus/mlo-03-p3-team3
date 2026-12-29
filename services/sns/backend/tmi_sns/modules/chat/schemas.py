from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)

from tmi_sns.common.schemas import UserSummary, UtcTimestamp

HANDLE_LIST = Field(min_length=1, max_length=19)
RequestId = Annotated[
    str, StringConstraints(min_length=1, max_length=36, pattern=r"^[A-Za-z0-9-]+$")
]

ReplyToId = Annotated[int, Field(gt=0)]


class RoomCreate(BaseModel):
    """1:1은 `{kind: "direct", handles: [상대]}`, 그룹은 `{kind: "group", title, handles}`."""

    model_config = ConfigDict(extra="forbid")

    kind: Literal["direct", "group"]
    handles: list[str] = HANDLE_LIST
    title: str | None = Field(default=None, max_length=50)

    @field_validator("title")
    @classmethod
    def strip_title(cls, value: str | None) -> str | None:
        value = value.strip() if value else None
        return value or None

    @model_validator(mode="after")
    def check_kind(self):
        if self.kind == "direct" and len(self.handles) != 1:
            raise ValueError("1:1 대화방은 상대 한 명만 지정합니다.")
        if self.kind == "direct" and self.title:
            raise ValueError("1:1 대화방에는 제목을 붙이지 않습니다.")
        return self


class Invite(BaseModel):
    model_config = ConfigDict(extra="forbid")

    handles: list[str] = HANDLE_LIST


class MessageCreate(BaseModel):
    """텍스트는 body 1–1000자, 글 공유는 ref_id(글 id) 필수에 body는 선택."""

    model_config = ConfigDict(extra="forbid")

    client_request_id: RequestId
    message_type: Literal["text", "post_share"] = "text"
    body: str = Field(default="", max_length=1000)
    ref_id: int | None = None
    reply_to_id: ReplyToId | None = None

    @model_validator(mode="after")
    def check_type(self):
        self.body = self.body.strip()
        if self.message_type == "text" and not self.body:
            raise ValueError("메시지를 입력해 주세요.")
        if self.message_type == "post_share" and self.ref_id is None:
            raise ValueError("공유할 글을 지정해 주세요.")
        if self.message_type == "text" and self.ref_id is not None:
            raise ValueError("텍스트 메시지에는 ref_id를 붙이지 않습니다.")
        return self


class MessageEdit(BaseModel):
    model_config = ConfigDict(extra="forbid")

    body: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]


class ReadMark(BaseModel):
    model_config = ConfigDict(extra="forbid")

    seq: int = Field(ge=0)


ReactionKind = Literal["heart", "like", "laugh", "wow", "sad", "angry", "question"]


class ReactionSet(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reaction: ReactionKind


class ReactionCount(BaseModel):
    reaction: ReactionKind
    count: int


class MessageReactions(BaseModel):
    reactions: list[ReactionCount] = Field(default_factory=list)
    my_reaction: ReactionKind | None = None


class ReplyPreview(BaseModel):
    """답장한 원본. 전송 취소했거나 볼 수 없는 원본은 내용 없이 준다."""

    id: int
    seq: int
    sender: UserSummary | None
    message_type: str
    body: str
    ref_id: int | None


class MessageResponse(MessageReactions):
    id: int
    # 보낸 화면이 어느 메시지가 저장됐는지 확인하고 못 보낸 것만 다시 보내는 데 쓴다.
    client_request_id: str
    room_id: int
    seq: int
    sender: UserSummary | None
    message_type: str
    body: str
    ref_id: int | None
    reply_to: ReplyPreview | None = None
    created_at: UtcTimestamp


class MemberResponse(BaseModel):
    user: UserSummary
    state: str


class RoomResponse(BaseModel):
    id: int
    kind: str
    title: str | None
    state: str
    members: list[MemberResponse]
    last_seq: int
    unread_count: int
    last_message: MessageResponse | None
    last_activity_at: UtcTimestamp
    can_delete: bool


class RoomList(BaseModel):
    items: list[RoomResponse]


class MessageList(BaseModel):
    items: list[MessageResponse]
    last_seq: int
    has_more: bool
