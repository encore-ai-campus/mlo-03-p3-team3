from typing import Annotated, Literal

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
)

from app.common.schemas import UtcTimestamp

_EMAIL_PATTERN = r"^[^@\s]+@[^@\s]+\.[^@\s]+$"


def _lower(value: str) -> str:
    return value.lower()


Email = Annotated[
    str,
    StringConstraints(strip_whitespace=True, max_length=255, pattern=_EMAIL_PATTERN),
    AfterValidator(_lower),
]
Password = Annotated[str, StringConstraints(min_length=8, max_length=64)]
Handle = Annotated[str, StringConstraints(pattern=r"^[a-z0-9_]{3,20}$")]
Nickname = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=30)]


class Agreement(BaseModel):
    type: Literal["terms", "privacy"]
    version: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=20)]


class SignupRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: Email
    password: Password
    handle: Handle
    nickname: Nickname
    agreements: list[Agreement] = Field(max_length=10)

    @field_validator("agreements")
    @classmethod
    def require_terms_and_privacy(cls, value: list[Agreement]) -> list[Agreement]:
        if not {"terms", "privacy"} <= {item.type for item in value}:
            raise ValueError("이용약관과 개인정보 처리방침에 모두 동의해야 합니다.")
        return value


class LoginRequest(BaseModel):
    email: Email
    # 로그인은 길이만 막는다. 형식 검사로 계정 존재 여부가 드러나지 않게 한다.
    password: Annotated[str, StringConstraints(min_length=1, max_length=64)]


class PasswordChangeRequest(BaseModel):
    current_password: Annotated[str, StringConstraints(min_length=1, max_length=64)]
    new_password: Password


class SignupResponse(BaseModel):
    handle: str
    nickname: str


class MeResponse(BaseModel):
    handle: str
    nickname: str
    avatar_url: str | None = None
    email: str
    role: str
    status: str
    personalized_ads: bool
    suspended_until: UtcTimestamp | None
    created_at: UtcTimestamp
