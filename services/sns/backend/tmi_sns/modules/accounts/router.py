from fastapi import APIRouter, Request, Response, status

from tmi_sns.common.deps import ActiveUser, CurrentUser, Db
from tmi_sns.common.ratelimit import limiter
from tmi_sns.core.config import settings
from tmi_sns.modules.accounts import business, service
from tmi_sns.modules.accounts.schemas import (
    BusinessCreate,
    BusinessResponse,
    BusinessUpdate,
    LoginRequest,
    MeResponse,
    PasswordChangeRequest,
    SignupRequest,
    SignupResponse,
)

router = APIRouter(prefix="/api", tags=["accounts"])
auth_router = APIRouter(prefix="/api", tags=["accounts"])

# 로그인 실패: 계정·IP별 10분에 5회 (API 공통 규칙 §1.6)
LOGIN_FAILURE_LIMIT = 5
LOGIN_FAILURE_WINDOW = 600


def _set_session_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        settings.session_cookie_name,
        token,
        max_age=settings.session_ttl_days * 24 * 3600,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
        path="/api",
    )


def _clear_session_cookie(response: Response) -> None:
    response.delete_cookie(
        settings.session_cookie_name,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
        path="/api",
    )


@router.post("/auth/signup", response_model=SignupResponse, status_code=status.HTTP_201_CREATED)
def signup(payload: SignupRequest, response: Response, db: Db) -> SignupResponse:
    user, token = service.signup(db, payload)
    _set_session_cookie(response, token)
    return SignupResponse(handle=user.handle, nickname=user.profile.nickname)


@auth_router.post("/auth/login", response_model=MeResponse)
def login(payload: LoginRequest, request: Request, response: Response, db: Db) -> MeResponse:
    client = request.client.host if request.client else "unknown"
    key = f"login-fail:{payload.email}:{client}"
    limiter.check(key, LOGIN_FAILURE_LIMIT, LOGIN_FAILURE_WINDOW)

    result = service.login(db, payload.email, payload.password)
    if result is None:
        limiter.hit(key, LOGIN_FAILURE_WINDOW)
        raise service.invalid_credentials()

    user, token = result
    _set_session_cookie(response, token)
    return service.me_response(db, user)


@auth_router.post("/auth/logout", status_code=status.HTTP_204_NO_CONTENT, response_class=Response)
def logout(request: Request, db: Db) -> Response:
    # 이미 로그아웃했거나 세션이 만료돼도 204로 응답하고 쿠키를 지운다.
    service.logout(db, request.cookies.get(settings.session_cookie_name))
    response = Response(status_code=status.HTTP_204_NO_CONTENT)
    _clear_session_cookie(response)
    return response


@auth_router.get("/auth/me", response_model=MeResponse)
def me(user: CurrentUser, db: Db) -> MeResponse:
    return service.me_response(db, user)


@router.patch("/me/password", status_code=status.HTTP_204_NO_CONTENT, response_class=Response)
def change_password(payload: PasswordChangeRequest, user: CurrentUser, db: Db) -> Response:
    service.change_password(db, user, payload.current_password, payload.new_password)
    response = Response(status_code=status.HTTP_204_NO_CONTENT)
    _clear_session_cookie(response)
    return response


@router.delete("/me", status_code=status.HTTP_204_NO_CONTENT, response_class=Response)
def withdraw(user: CurrentUser, db: Db) -> Response:
    service.withdraw(db, user)
    response = Response(status_code=status.HTTP_204_NO_CONTENT)
    _clear_session_cookie(response)
    return response


@router.get("/me/business-profile", response_model=BusinessResponse)
def read_business(user: CurrentUser, db: Db) -> BusinessResponse:
    return business.read(db, user)


@router.post(
    "/me/business-profile", response_model=BusinessResponse, status_code=status.HTTP_201_CREATED
)
def convert_to_business(payload: BusinessCreate, user: ActiveUser, db: Db) -> BusinessResponse:
    return business.convert(db, user, payload)


@router.patch("/me/business-profile", response_model=BusinessResponse)
def edit_business(payload: BusinessUpdate, user: ActiveUser, db: Db) -> BusinessResponse:
    return business.edit(db, user, payload)
