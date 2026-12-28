from typing import Annotated, Literal
from urllib.parse import urlsplit

from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    with_config,
)
from typing_extensions import TypedDict

from tmi_sns.common.schemas import UtcTimestamp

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


AccountType = Literal["personal", "business", "creator"]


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
    account_type: AccountType
    # 관리자가 등록한 활성 광고주. 광고 메뉴를 보여 줄지 정한다.
    is_advertiser: bool = False
    personalized_ads: bool
    suspended_until: UtcTimestamp | None
    created_at: UtcTimestamp


# ---- 광고용 계정 (#220) ----

BusinessType = Literal["business", "creator"]
BusinessCategory = Literal[
    "photographer",  # 사진작가
    "cafe_restaurant",  # 카페·음식점
    "fashion",  # 의류·잡화
    "workshop",  # 공방·클래스
    "local_shop",  # 지역 가게
    "writer",  # 작가·블로거
    "musician",  # 음악가
    "education",  # 교육
    "nonprofit",  # 비영리 단체
    "etc",  # 기타
]


def _blank_to_none(value: object) -> object:
    return None if isinstance(value, str) and not value.strip() else value


def _web_address(value: str) -> str:
    """http·https 주소만 받는다. 앞부분이 없으면 https://를 붙인다."""
    if "://" not in value:
        value = f"https://{value}"
    message = "웹사이트 주소를 확인해 주세요."
    if any(char.isspace() or ord(char) < 32 for char in value) or "\\" in value:
        raise ValueError(message)
    try:
        parts = urlsplit(value)
        _ = parts.port  # 숫자가 아니면 ValueError
    except ValueError:
        raise ValueError(message) from None
    host = parts.hostname or ""
    # 계정 정보가 든 주소(https://user@host)는 다른 사이트처럼 보이게 속일 수 있어 막는다.
    if parts.scheme not in ("http", "https") or "." not in host.strip(".") or "@" in parts.netloc:
        raise ValueError(message)
    if len(value) > 255:
        raise ValueError("웹사이트 주소는 255자까지 쓸 수 있어요.")
    return value


PublicEmail = Annotated[Email | None, BeforeValidator(_blank_to_none)]
PublicPhone = Annotated[
    Annotated[
        str,
        StringConstraints(
            strip_whitespace=True, min_length=7, max_length=20, pattern=r"^\+?[0-9][0-9 ()-]*$"
        ),
    ]
    | None,
    BeforeValidator(_blank_to_none),
]
Website = Annotated[
    Annotated[
        str,
        StringConstraints(strip_whitespace=True, max_length=255),
        AfterValidator(_web_address),
    ]
    | None,
    BeforeValidator(_blank_to_none),
]


class BusinessCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: BusinessType
    category: BusinessCategory
    show_category: bool = True
    public_email: PublicEmail = None
    public_phone: PublicPhone = None
    website: Website = None
    show_contact: bool = False


@with_config(ConfigDict(extra="forbid"))
class BusinessUpdate(TypedDict, total=False):
    type: BusinessType
    category: BusinessCategory
    show_category: bool
    public_email: PublicEmail
    public_phone: PublicPhone
    website: Website
    show_contact: bool


class BusinessResponse(BaseModel):
    """본인에게만 준다. 숨긴 항목도 들어 있다."""

    model_config = ConfigDict(from_attributes=True)

    type: BusinessType
    category: str
    show_category: bool
    public_email: str | None
    public_phone: str | None
    website: str | None
    show_contact: bool
    created_at: UtcTimestamp
    updated_at: UtcTimestamp


class BusinessContact(BaseModel):
    email: str | None
    phone: str | None


class PublicBusiness(BaseModel):
    type: BusinessType
    category: str | None
    website: str | None
    contact: BusinessContact | None
