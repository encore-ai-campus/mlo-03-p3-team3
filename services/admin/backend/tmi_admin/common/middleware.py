"""요청 ID와 Origin 검사 (BE-CORE-07)."""

import logging
import re
import uuid
from contextvars import ContextVar
from urllib.parse import urlsplit

from fastapi import FastAPI, Request

from tmi_admin.core.config import settings
from tmi_admin.core.errors import error_response, forbidden

request_id_var: ContextVar[str] = ContextVar("request_id", default="-")
logger = logging.getLogger("app.access")

_SAFE_REQUEST_ID = re.compile(r"^[A-Za-z0-9._-]{1,36}$")
_STATE_CHANGING = {"POST", "PUT", "PATCH", "DELETE"}
CREATOR_API = "/api/admin/creators"


def creator_request(path: str) -> bool:
    return path == CREATOR_API or path.startswith(f"{CREATOR_API}/")


def origin_allowed(origin: str, host: str | None) -> bool:
    origin = origin.rstrip("/")
    if origin in settings.allowed_origins:
        return True
    # 같은 출처: HAProxy·Nginx 뒤에서도 Host 헤더가 그대로 전달된다는 전제.
    return host is not None and urlsplit(origin).netloc == host


def register_middleware(app: FastAPI) -> None:
    @app.middleware("http")
    async def request_context(request: Request, call_next):
        incoming = request.headers.get("x-request-id", "")
        request_id = incoming if _SAFE_REQUEST_ID.fullmatch(incoming) else uuid.uuid4().hex
        token = request_id_var.set(request_id)
        try:
            path = request.url.path
            creator_api = creator_request(path)
            if creator_api:
                path = CREATOR_API
            request.state.access_log_path = path
            origin = request.headers.get("origin")
            if (
                request.method in _STATE_CHANGING
                and origin is not None
                and not origin_allowed(origin, request.headers.get("host"))
            ):
                response = error_response(forbidden("허용되지 않은 출처의 요청입니다."))
            else:
                response = await call_next(request)
            response.headers["X-Request-ID"] = request_id
            if creator_api:
                response.headers["Cache-Control"] = "no-store"
            logger.info(
                "%s %s %s request_id=%s",
                request.method,
                path,
                response.status_code,
                request_id,
            )
            return response
        finally:
            request_id_var.reset(token)
