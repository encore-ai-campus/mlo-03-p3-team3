"""인증·권한 의존성 (BE-CORE-05, BE-ACC-07).

쿠키의 세션을 확인한 뒤 서버에서 조회한 회원으로 권한을 검사한다.
본문·쿼리의 user_id로 권한을 판단하지 않는다.
"""

from collections.abc import Callable
from datetime import timedelta
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy import select
from sqlalchemy.orm import Session
from starlette.requests import HTTPConnection

from tmi_admin.core.config import settings
from tmi_admin.core.errors import AppError, auth_required, forbidden
from tmi_admin.core.security import token_hash
from tmi_admin.db.base import utcnow
from tmi_admin.db.session import get_db
from tmi_admin.modules.accounts.models import User, UserSession

# 마지막 사용 시각은 5분에 한 번만 갱신한다(요청마다 쓰면 DB 쓰기 부하가 커진다).
_TOUCH_INTERVAL = timedelta(minutes=5)

Db = Annotated[Session, Depends(get_db)]


def _session_from_cookie(request: HTTPConnection, db: Session) -> UserSession | None:
    token = request.cookies.get(settings.session_cookie_name)
    if not token:
        return None
    return db.scalar(select(UserSession).where(UserSession.token_hash == token_hash(token)))


def get_current_user(request: Request, db: Db) -> User:
    session = _session_from_cookie(request, db)
    if session is None or session.revoked_at is not None:
        raise auth_required()

    now = utcnow()
    if session.expires_at <= now:
        raise AppError(401, "SESSION_EXPIRED", "로그인이 만료되었습니다. 다시 로그인해 주세요.")

    user = db.get(User, session.user_id)
    if user is None or user.status == "withdrawn":
        raise auth_required()

    if now - session.last_seen_at >= _TOUCH_INTERVAL:
        session.last_seen_at = now
        session.expires_at = now + timedelta(days=settings.session_ttl_days)
        user.last_active_at = now
        db.commit()

    request.state.session_id = session.id
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


def require_role(*roles: str) -> Callable[[User], User]:
    """관리자 API용. 상위 역할이 하위 권한을 자동으로 갖지 않으므로 허용 역할을 모두 적는다."""

    def check(user: CurrentUser) -> User:
        if user.role not in roles:
            raise forbidden()
        return user

    return check
