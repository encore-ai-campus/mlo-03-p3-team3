"""광고용(비즈니스) 계정 전환 (#219·#220). 로그인 계정은 그대로 두고 정보 한 줄을 붙인다."""

from typing import Literal

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from tmi_sns.core.errors import AppError, not_found
from tmi_sns.db.base import utcnow
from tmi_sns.modules.accounts.models import BusinessProfile, User
from tmi_sns.modules.accounts.schemas import (
    BusinessContact,
    BusinessCreate,
    BusinessResponse,
    BusinessUpdate,
    PublicBusiness,
)


def _already() -> AppError:
    return AppError(409, "ALREADY_BUSINESS", "이미 비즈니스 도구를 켠 계정이에요.")


def _active(db: Session, user_id: int, lock: bool = False) -> BusinessProfile | None:
    row = db.get(BusinessProfile, user_id, with_for_update=lock, populate_existing=lock)
    return row if row is not None and row.status == "active" else None


def account_type(db: Session, user: User) -> Literal["personal", "business", "creator"]:
    row = _active(db, user.id)
    return row.type if row else "personal"


def read(db: Session, user: User) -> BusinessResponse:
    row = _active(db, user.id)
    if row is None:
        raise not_found("비즈니스 도구를 켜지 않은 계정이에요.")
    return BusinessResponse.model_validate(row)


def convert(db: Session, user: User, payload: BusinessCreate) -> BusinessResponse:
    user_id = user.id
    row = db.get(BusinessProfile, user_id, with_for_update=True)
    if row is None:
        row = BusinessProfile(user_id=user_id)
        db.add(row)
    elif row.status == "active":
        raise _already()
    # 꺼 둔 계정이 다시 켜면 이전 값을 남기지 않고 이번에 보낸 값으로 바꾼다.
    for name, value in payload.model_dump().items():
        setattr(row, name, value)
    row.status = "active"
    try:
        db.commit()
    except IntegrityError:
        # 같은 회원이 동시에 두 번 보낸 경우
        db.rollback()
        raise _already() from None
    return BusinessResponse.model_validate(row)


def edit(db: Session, user: User, payload: BusinessUpdate) -> BusinessResponse:
    row = _active(db, user.id, lock=True)
    if row is None:
        raise not_found("비즈니스 도구를 켜지 않은 계정이에요.")
    for name, value in payload.items():
        setattr(row, name, value)
    row.updated_at = utcnow()
    db.commit()
    return BusinessResponse.model_validate(row)


def public_view(db: Session, owner: User, viewer: User | None) -> PublicBusiness | None:
    """다른 사람에게 보이는 정보. 본인이 끈 항목은 빼고, 연락처는 로그인한 사람에게만 준다."""
    row = _active(db, owner.id)
    if row is None:
        return None
    contact = None
    if viewer is not None and row.show_contact and (row.public_email or row.public_phone):
        contact = BusinessContact(email=row.public_email, phone=row.public_phone)
    return PublicBusiness(
        type=row.type,
        category=row.category if row.show_category else None,
        website=row.website,
        contact=contact,
    )


def clear_contacts(db: Session, user_id: int) -> None:
    """탈퇴할 때 공개 연락처를 지운다. commit은 호출한 쪽이 한다."""
    row = db.get(BusinessProfile, user_id)
    if row is not None:
        row.public_email = row.public_phone = row.website = None
