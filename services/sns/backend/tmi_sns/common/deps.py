"""인증·권한 의존성 (BE-CORE-05, BE-ACC-07).

라우터는 Depends(get_current_user)·Depends(require_active)만 쓴다.
본문·쿼리의 user_id로 권한을 판단하지 않는다.
"""

from datetime import timedelta
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy import select
from sqlalchemy.orm import Session
from starlette.requests import HTTPConnection

from tmi_sns.core.config import settings
from tmi_sns.core.errors import AppError, auth_required
from tmi_sns.core.security import token_hash
from tmi_sns.db.base import utcnow
from tmi_sns.db.session import get_db
from tmi_sns.modules.accounts.models import User, UserSession

# 마지막 사용 시각은 5분에 한 번만 갱신한다(요청마다 쓰면 DB 쓰기 부하가 커진다).
_TOUCH_INTERVAL = timedelta(minutes=5)

# DB 세션과 슬롯은 핸들러에서만 쓰고 미디어 응답 전송 전에 반환한다.
Db = Annotated[Session, Depends(get_db, scope="function")]


def _session_from_cookie(
    request: HTTPConnection, db: Session
) -> tuple[UserSession | None, User | None]:
    """세션과 그 회원. 모든 요청이 거치므로 한 번에 읽는다."""
    token = request.cookies.get(settings.session_cookie_name)
    if not token:
        return None, None
    found = db.execute(
        select(UserSession, User)
        .outerjoin(User, User.id == UserSession.user_id)
        .where(UserSession.token_hash == token_hash(token))
    ).one_or_none()
    return found.tuple() if found else (None, None)


def _resolve_user(request: HTTPConnection, db: Session, required: bool) -> User | None:
    session, user = _session_from_cookie(request, db)
    if session is None or session.revoked_at is not None:
        if required:
            raise auth_required()
        return None

    now = utcnow()
    if session.expires_at <= now:
        if required:
            raise AppError(401, "SESSION_EXPIRED", "로그인이 만료되었습니다. 다시 로그인해 주세요.")
        return None

    if user is None or user.status == "withdrawn":
        if required:
            raise auth_required()
        return None

    if now - session.last_seen_at >= _TOUCH_INTERVAL:
        session.last_seen_at = now
        session.expires_at = now + timedelta(days=settings.session_ttl_days)
        user.last_active_at = now
        db.commit()

    request.state.session_id = session.id
    return user


def get_current_user(request: Request, db: Db) -> User:
    user = _resolve_user(request, db, required=True)
    assert user is not None
    return user


def get_optional_user(request: Request, db: Db) -> User | None:
    """비회원도 호출할 수 있는 API용. 세션이 잘못돼도 오류 대신 비회원으로 본다."""
    return _resolve_user(request, db, required=False)


def connection_user(connection: HTTPConnection, db: Session) -> User | None:
    """WebSocket처럼 Depends 밖에서 세션 쿠키로 회원을 찾을 때 쓴다. 없거나 만료면 None."""
    return _resolve_user(connection, db, required=False)


CurrentUser = Annotated[User, Depends(get_current_user)]
OptionalUser = Annotated[User | None, Depends(get_optional_user)]


def require_active(user: CurrentUser) -> User:
    """쓰기 API용. 정지 회원은 읽기만 허용한다."""
    if user.is_suspended(utcnow()):
        raise AppError(403, "ACCOUNT_SUSPENDED", "이용이 정지된 계정은 글을 쓸 수 없습니다.")
    return user


ActiveUser = Annotated[User, Depends(require_active)]
