"""공통 오류 형식 {"detail", "code"} (BE-CORE-03, API 명세 §1.4)."""

import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from sqlalchemy.exc import SQLAlchemyError

logger = logging.getLogger("app.errors")


class AppError(Exception):
    def __init__(
        self,
        status_code: int,
        code: str,
        detail: str,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(detail)
        self.status_code = status_code
        self.code = code
        self.detail = detail
        self.headers = headers


def auth_required() -> AppError:
    return AppError(401, "AUTH_REQUIRED", "로그인이 필요합니다.")


def forbidden(detail: str = "권한이 없습니다.") -> AppError:
    return AppError(403, "FORBIDDEN", detail)


def not_found(detail: str = "대상을 찾을 수 없습니다.") -> AppError:
    return AppError(404, "NOT_FOUND", detail)


def service_unavailable() -> AppError:
    return AppError(503, "SERVICE_UNAVAILABLE", "잠시 후 다시 시도해 주세요.")


def error_response(error: AppError) -> JSONResponse:
    return JSONResponse(
        status_code=error.status_code,
        content={"detail": error.detail, "code": error.code},
        headers=error.headers,
    )


def register_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def handle_app_error(_: Request, error: AppError) -> JSONResponse:
        return error_response(error)

    @app.exception_handler(SQLAlchemyError)
    async def handle_db_error(request: Request, error: SQLAlchemyError) -> JSONResponse:
        # SQL·스택 트레이스는 응답에 넣지 않고 서버 로그에만 남긴다.
        # WebSocket 연결에는 method가 없다.
        method = getattr(request, "method", "WS")
        path = getattr(request.state, "access_log_path", request.url.path)
        logger.error("DB 오류 %s %s: %s", method, path, type(error).__name__)
        return error_response(service_unavailable())
