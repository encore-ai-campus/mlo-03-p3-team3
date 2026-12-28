from socket import gethostname

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from tmi_advertiser.common.middleware import register_middleware
from tmi_advertiser.core.config import settings
from tmi_advertiser.core.errors import register_error_handlers
from tmi_advertiser.modules.accounts.router import auth_router
from tmi_advertiser.modules.ads.advertiser import router as advertiser_router
from tmi_advertiser.modules.ads.billing import router as billing_router
from tmi_advertiser.modules.ads.editing import router as editing_router


def create_app() -> FastAPI:
    app = FastAPI(title="TMI API · advertiser")
    register_error_handlers(app)
    register_middleware(app)
    app.include_router(auth_router)
    # 심사 제출 주소가 /campaigns/{id}/{step}보다 먼저 맞아야 한다.
    app.include_router(editing_router)
    app.include_router(billing_router)
    app.include_router(advertiser_router)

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
