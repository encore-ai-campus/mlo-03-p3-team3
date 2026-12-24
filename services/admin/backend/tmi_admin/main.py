from socket import gethostname

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from tmi_admin.common.middleware import register_middleware
from tmi_admin.core.config import settings
from tmi_admin.core.errors import register_error_handlers
from tmi_admin.modules.accounts.router import auth_router
from tmi_admin.modules.admin.router import router as admin_router


def create_app() -> FastAPI:
    app = FastAPI(title="TMI API · admin")
    register_error_handlers(app)
    register_middleware(app)
    app.include_router(auth_router)
    app.include_router(admin_router)

    # 운영 환경에서 미디어는 Nginx가 제공한다.
    if settings.media_serve_local and settings.media_root:
        app.mount(
            settings.media_url_prefix.rstrip("/"),
            StaticFiles(directory=settings.media_root, check_dir=False),
            name="media",
        )

    @app.get("/api/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "server": gethostname()}

    return app


app = create_app()
