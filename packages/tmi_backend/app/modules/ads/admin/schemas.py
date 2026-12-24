from datetime import UTC, datetime
from typing import Annotated, ClassVar, Literal, Self

from pydantic import AfterValidator, AwareDatetime, BaseModel, ConfigDict, Field, model_validator

# DB의 INT 범위
Points = Annotated[int, Field(ge=1, le=2_000_000_000)]
Name = Annotated[str, Field(min_length=1, max_length=100)]


def _to_utc(value: datetime) -> datetime:
    """DB는 시간대 없는 UTC를 밀리초까지 저장한다."""
    value = value.astimezone(UTC).replace(tzinfo=None)
    return value.replace(microsecond=value.microsecond // 1000 * 1000)


UtcInput = Annotated[AwareDatetime, AfterValidator(_to_utc)]


class Body(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Edit(Body):
    """보낸 항목만 바꾼다. 값을 비울 수 있는 항목이 아니면 null을 받지 않는다."""

    nullable: ClassVar[tuple[str, ...]] = ()

    reason: str = Field(default="", max_length=500)

    @model_validator(mode="after")
    def has_change(self) -> Self:
        changes = self.changes()
        if not changes:
            raise ValueError("바꿀 항목을 하나 이상 보내세요.")
        if any(value is None and name not in self.nullable for name, value in changes.items()):
            raise ValueError("비울 수 없는 항목입니다.")
        return self

    def changes(self) -> dict:
        return {name: getattr(self, name) for name in self.model_fields_set - {"reason"}}


class AdvertiserCreate(Body):
    name: Name
    handle: Annotated[str, Field(pattern=r"^[a-z0-9_]{3,20}$")]


class AdvertiserEdit(Edit):
    name: Name | None = None
    status: Literal["active", "suspended"] | None = None


Objective = Literal["awareness", "traffic", "engagement"]


class CampaignCreate(Body):
    advertiser_id: Annotated[int, Field(gt=0)]
    name: Name
    objective: Objective
    bid_type: Literal["cpm", "cpc"]
    bid_amount: Points
    daily_budget: Points
    total_budget: Points
    starts_at: UtcInput
    ends_at: UtcInput


class CampaignEdit(Edit):
    name: Name | None = None
    objective: Objective | None = None
    bid_amount: Points | None = None
    daily_budget: Points | None = None
    total_budget: Points | None = None
    starts_at: UtcInput | None = None
    ends_at: UtcInput | None = None


class StateChange(Body):
    reason: str = Field(default="", max_length=500)


class TagTarget(Body):
    type: Literal["tag"]
    name: Annotated[str, Field(min_length=1, max_length=50)]


class KeywordTarget(Body):
    type: Literal["keyword"]
    keyword_id: Annotated[int, Field(gt=0)]


Target = Annotated[TagTarget | KeywordTarget, Field(discriminator="type")]
Targets = Annotated[list[Target], Field(max_length=20)]
Placement = Literal["feed", "search", "tag"]
FrequencyCap = Annotated[int, Field(ge=1, le=20)]


class GroupCreate(Body):
    placement: Placement
    frequency_cap_daily: FrequencyCap = 3
    use_interest: bool = False
    targets: Targets = []


class GroupEdit(Edit):
    frequency_cap_daily: FrequencyCap | None = None
    use_interest: bool | None = None
    targets: Targets | None = None
    status: Literal["active", "paused"] | None = None


Headline = Annotated[str, Field(min_length=1, max_length=40)]
Copy = Annotated[str, Field(min_length=1, max_length=200)]
Id = Annotated[int, Field(gt=0)]


class CreativeCreate(Body):
    headline: Headline
    body: Copy
    media_id: Id | None = None
    landing_type: Literal["profile", "post"] = "profile"
    landing_post_id: Id | None = None


class CreativeEdit(Edit):
    nullable: ClassVar[tuple[str, ...]] = ("media_id", "landing_post_id")

    headline: Headline | None = None
    body: Copy | None = None
    media_id: Id | None = None
    landing_type: Literal["profile", "post"] | None = None
    landing_post_id: Id | None = None


class Review(Body):
    decision: Literal["approved", "rejected", "suspended"]
    # 심사자가 본 소재의 버전. 그 뒤에 내용이 바뀌었으면 처리하지 않는다.
    version: Annotated[int, Field(ge=1)]
    note: str = Field(default="", max_length=300)

    @model_validator(mode="after")
    def note_for_refusal(self) -> Self:
        if self.decision != "approved" and not self.note:
            raise ValueError("반려하거나 중단하는 이유를 적어 주세요.")
        return self
