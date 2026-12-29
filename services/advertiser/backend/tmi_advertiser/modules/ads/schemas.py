from datetime import UTC, datetime
from typing import Annotated, ClassVar, Literal, Self
from urllib.parse import urlsplit

from pydantic import AfterValidator, AwareDatetime, BaseModel, ConfigDict, Field, model_validator

from tmi_advertiser.common.schemas import UtcTimestamp

# DB의 INT 범위
Won = Annotated[int, Field(ge=1, le=2_000_000_000)]
Name = Annotated[str, Field(min_length=1, max_length=100)]
Id = Annotated[int, Field(gt=0)]


def _to_utc(value: datetime) -> datetime:
    """DB는 시간대 없는 UTC를 밀리초까지 저장한다."""
    value = value.astimezone(UTC).replace(tzinfo=None)
    return value.replace(microsecond=value.microsecond // 1000 * 1000)


UtcInput = Annotated[AwareDatetime, AfterValidator(_to_utc)]


def _https(value: str) -> str:
    """접속해 보지는 않는다. 안전한 곳인지는 운영자가 심사한다."""
    try:
        parts = urlsplit(value)
        host = parts.hostname
        _ = parts.port
    except ValueError:
        host = None
    if (
        host is None
        or parts.scheme != "https"
        or not value.startswith("https://")
        or "@" in parts.netloc
        or "\\" in value
        or any(char.isspace() or not char.isprintable() for char in value)
    ):
        raise ValueError("https://로 시작하는 주소를 넣어 주세요.")
    return value


Link = Annotated[str, Field(max_length=500), AfterValidator(_https)]


class Body(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Edit(Body):
    """보낸 항목만 바꾼다. 비울 수 있는 항목이 아니면 null을 받지 않는다."""

    nullable: ClassVar[tuple[str, ...]] = ()

    @model_validator(mode="after")
    def has_change(self) -> Self:
        changes = self.changes()
        if not changes:
            raise ValueError("바꿀 항목을 하나 이상 보내세요.")
        if any(value is None and name not in self.nullable for name, value in changes.items()):
            raise ValueError("비울 수 없는 항목입니다.")
        return self

    def changes(self) -> dict:
        return {name: getattr(self, name) for name in self.model_fields_set}


class Profile(BaseModel):
    advertiser_id: int
    company_name: str
    email: str
    contact_name: str | None
    contact_phone: str | None
    status: Literal["APPROVED", "SUSPENDED"]
    suspend_reason: str | None


class ProfileEdit(Edit):
    nullable: ClassVar[tuple[str, ...]] = ("contact_name", "contact_phone")

    company_name: Name | None = None
    contact_name: Annotated[str, Field(max_length=50)] | None = None
    contact_phone: Annotated[str, Field(pattern=r"^[0-9+() -]{0,20}$")] | None = None


class CampaignCreate(Body):
    name: Name
    objective: Literal["TRAFFIC"] = "TRAFFIC"
    starts_at: UtcInput
    ends_at: UtcInput
    total_budget: Won
    daily_budget: Won


class CampaignEdit(Edit):
    name: Name | None = None
    starts_at: UtcInput | None = None
    ends_at: UtcInput | None = None
    total_budget: Won | None = None
    daily_budget: Won | None = None


class Targeting(Body):
    # 비어 있으면 모든 회원에게 보인다.
    interest_ids: Annotated[list[Annotated[str, Field(max_length=40)]], Field(max_length=20)] = []
    # 태그 이름. 관심사와 함께 고르면 둘 중 하나에만 관심이 있어도 보인다.
    tags: Annotated[list[Annotated[str, Field(max_length=60)]], Field(max_length=20)] = []
    placements: Annotated[list[Literal["FEED"]], Field(min_length=1, max_length=1)] = ["FEED"]


class GroupCreate(Body):
    name: Name
    targeting: Targeting = Targeting()
    enabled: bool = True


class GroupEdit(Edit):
    name: Name | None = None
    targeting: Targeting | None = None
    enabled: bool | None = None


class GroupTargeting(BaseModel):
    interest_ids: list[str]
    placements: list[str]
    tags: list[str] = Field(default=[], exclude_if=lambda value: not value)


class Group(BaseModel):
    group_id: int
    campaign_id: int
    name: str | None
    enabled: bool
    targeting: GroupTargeting


class GroupList(BaseModel):
    items: list[Group]


class Option(BaseModel):
    id: str
    name: str


class TagNames(BaseModel):
    items: list[str]


class Options(BaseModel):
    interests: list[Option]
    placements: list[Option]
    # 클릭 한 번에 빠지는 가상 광고비
    cpc_amount: int


class CreativeCreate(Body):
    name: Name
    headline: Annotated[str, Field(min_length=1, max_length=40)]
    body: Annotated[str, Field(min_length=1, max_length=200)]
    media_id: Id | None = None
    landing_url: Link
    enabled: bool = True


class CreativeEdit(Edit):
    nullable: ClassVar[tuple[str, ...]] = ("media_id",)

    name: Name | None = None
    headline: Annotated[str, Field(min_length=1, max_length=40)] | None = None
    body: Annotated[str, Field(min_length=1, max_length=200)] | None = None
    media_id: Id | None = None
    landing_url: Link | None = None
    enabled: bool | None = None


class Creative(BaseModel):
    creative_id: int
    group_id: int
    name: str | None
    headline: str
    body: str
    media_id: int | None
    image_url: str | None
    landing_type: Literal["url", "post", "profile"]
    landing_url: str | None
    post_id: int | None
    post_title: str | None
    enabled: bool
    review_status: Literal["DRAFT", "PENDING", "APPROVED", "REJECTED", "SUSPENDED"]
    review_version: int
    review_note: str | None
    reviewed_at: UtcTimestamp | None


class CreativeList(BaseModel):
    items: list[Creative]
