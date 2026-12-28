from datetime import timedelta

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from tmi_sns.common.outbox import write_event
from tmi_sns.core.config import settings
from tmi_sns.core.errors import AppError
from tmi_sns.core.security import (
    burn_password_check,
    hash_password,
    new_session_token,
    token_hash,
    verify_password,
)
from tmi_sns.db.base import utcnow
from tmi_sns.modules.accounts import business
from tmi_sns.modules.accounts.models import Profile, TermsAgreement, User, UserSession
from tmi_sns.modules.accounts.schemas import MeResponse, SignupRequest
from tmi_sns.modules.ads.promote import is_advertiser
from tmi_sns.modules.media.service import avatar_url
from tmi_sns.modules.social.service import remove_follows_of


def invalid_credentials() -> AppError:
    return AppError(401, "INVALID_CREDENTIALS", "이메일 또는 비밀번호가 올바르지 않습니다.")


def _taken_error(db: Session, email: str, handle: str) -> AppError | None:
    if db.scalar(select(User.id).where(User.email == email)) is not None:
        return AppError(409, "EMAIL_TAKEN", "이미 가입된 이메일입니다.")
    if db.scalar(select(User.id).where(User.handle == handle)) is not None:
        return AppError(409, "HANDLE_TAKEN", "이미 사용 중인 핸들입니다.")
    return None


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


def signup(db: Session, payload: SignupRequest) -> tuple[User, str]:
    """회원·프로필·약관 동의·outbox를 한 트랜잭션에 만들고, 바로 로그인 세션을 연다(API Q-5)."""
    error = _taken_error(db, payload.email, payload.handle)
    if error:
        raise error

    user = User(
        email=payload.email,
        password_hash=hash_password(payload.password),
        handle=payload.handle,
    )
    user.profile = Profile(nickname=payload.nickname)
    db.add(user)
    try:
        db.flush()
    except IntegrityError:
        # 동시에 같은 이메일·핸들로 가입한 경우
        db.rollback()
        raise _taken_error(db, payload.email, payload.handle) or AppError(
            409, "INVALID_STATE", "가입을 처리하지 못했습니다. 다시 시도해 주세요."
        ) from None

    for item in {(a.type, a.version) for a in payload.agreements}:
        db.add(TermsAgreement(user_id=user.id, terms_type=item[0], terms_version=item[1]))
    write_event(db, "account.created", "user", user.id, {"user_id": user.id})
    token = _open_session(db, user)
    db.commit()
    return user, token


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
    """현재 비밀번호를 확인하고, 지금 쓰는 세션을 뺀 나머지 세션을 모두 끊는다(U03)."""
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


def withdraw(db: Session, user: User) -> None:
    """탈퇴: 상태 변경, 모든 세션 폐기, 팔로우 관계 삭제(BE-ACC-06).

    email·handle 익명화는 보존 정책(ERD D-5)이 정해진 뒤 추가한다.
    """
    now = utcnow()
    user.status = "withdrawn"
    user.withdrawn_at = now
    db.execute(
        update(UserSession)
        .where(UserSession.user_id == user.id, UserSession.revoked_at.is_(None))
        .values(revoked_at=now)
    )
    remove_follows_of(db, user.id)
    business.clear_contacts(db, user.id)
    write_event(db, "account.withdrawn", "user", user.id, {"user_id": user.id})
    db.commit()


def me_response(db: Session, user: User) -> MeResponse:
    suspended = user.is_suspended(utcnow())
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
        account_type=business.account_type(db, user),
        is_advertiser=is_advertiser(db, user),
        personalized_ads=user.personalized_ads,
        suspended_until=user.suspended_until if suspended else None,
        created_at=user.created_at,
    )
