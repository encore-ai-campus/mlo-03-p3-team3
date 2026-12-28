from datetime import timedelta

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from tmi_advertiser.core.config import settings
from tmi_advertiser.core.errors import AppError
from tmi_advertiser.core.security import (
    burn_password_check,
    hash_password,
    new_session_token,
    token_hash,
    verify_password,
)
from tmi_advertiser.db.base import utcnow
from tmi_advertiser.modules.accounts.models import BusinessProfile, User, UserSession
from tmi_advertiser.modules.accounts.schemas import MeResponse
from tmi_advertiser.modules.media.avatars import avatar_url


def invalid_credentials() -> AppError:
    return AppError(401, "INVALID_CREDENTIALS", "이메일 또는 비밀번호가 올바르지 않습니다.")


def _open_session(db: Session, user: User) -> str:
    token = new_session_token()
    now = utcnow()
    db.add(
        UserSession(
            user_id=user.id,
            token_hash=token_hash(token),
            expires_at=now + timedelta(days=settings.session_ttl_days),
            last_seen_at=now,
            created_at=now,
        )
    )
    return token


def login(db: Session, email: str, password: str) -> tuple[User, str] | None:
    """성공하면 (회원, 토큰). 계정 없음·비밀번호 틀림·탈퇴는 모두 None(같은 401로 응답)."""
    user = db.scalar(select(User).where(User.email == email))
    if user is None:
        burn_password_check(password)
        return None
    if not verify_password(password, user.password_hash) or user.status == "withdrawn":
        return None

    user.last_active_at = utcnow()
    token = _open_session(db, user)
    db.commit()
    return user, token


def logout(db: Session, token: str | None) -> None:
    if not token:
        return
    db.execute(
        update(UserSession)
        .where(UserSession.token_hash == token_hash(token), UserSession.revoked_at.is_(None))
        .values(revoked_at=utcnow())
    )
    db.commit()


def change_password(
    db: Session, user: User, current_password: str, new_password: str, keep_session_id: int
) -> None:
    """SNS와 같은 계정이라 SNS 비밀번호도 바뀐다. 지금 쓰는 세션만 남기고 모두 끊는다."""
    if not verify_password(current_password, user.password_hash):
        raise AppError(422, "INVALID_PASSWORD", "현재 비밀번호가 올바르지 않습니다.")

    user.password_hash = hash_password(new_password)
    db.execute(
        update(UserSession)
        .where(
            UserSession.user_id == user.id,
            UserSession.id != keep_session_id,
            UserSession.revoked_at.is_(None),
        )
        .values(revoked_at=utcnow())
    )
    db.commit()


def me_response(db: Session, user: User) -> MeResponse:
    suspended = user.is_suspended(utcnow())
    business = db.get(BusinessProfile, user.id)
    return MeResponse(
        handle=user.handle,
        nickname=user.profile.nickname,
        avatar_url=avatar_url(user.profile),
        email=user.email,
        role=user.role,
        # 정지 기간이 지난 계정은 활성으로 보여 준다.
        status="suspended"
        if suspended
        else ("active" if user.status == "suspended" else user.status),
        account_type=business.type if business and business.status == "active" else "personal",
        personalized_ads=user.personalized_ads,
        suspended_until=user.suspended_until if suspended else None,
        created_at=user.created_at,
    )
