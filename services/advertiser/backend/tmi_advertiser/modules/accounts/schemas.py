from typing import Annotated, Literal

from pydantic import (
    AfterValidator,
    BaseModel,
    StringConstraints,
)

from tmi_advertiser.common.schemas import UtcTimestamp

_EMAIL_PATTERN = r"^[^@\s]+@[^@\s]+\.[^@\s]+$"


def _lower(value: str) -> str:
    return value.lower()


Email = Annotated[
    str,
    StringConstraints(strip_whitespace=True, max_length=255, pattern=_EMAIL_PATTERN),
    AfterValidator(_lower),
]


AccountType = Literal["personal", "business", "creator"]


class LoginRequest(BaseModel):
    email: Email
    # 로그인은 길이만 막는다. 형식 검사로 계정 존재 여부가 드러나지 않게 한다.
    password: Annotated[str, StringConstraints(min_length=1, max_length=64)]


class PasswordChangeRequest(BaseModel):
    current_password: Annotated[str, StringConstraints(min_length=1, max_length=64)]
    new_password: Annotated[str, StringConstraints(min_length=8, max_length=64)]


class MeResponse(BaseModel):
    handle: str
    nickname: str
    avatar_url: str | None = None
    email: str
    role: str
    status: str
    account_type: AccountType
    personalized_ads: bool
    suspended_until: UtcTimestamp | None
    created_at: UtcTimestamp
