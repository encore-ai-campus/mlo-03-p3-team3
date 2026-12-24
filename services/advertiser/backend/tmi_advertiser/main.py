from socket import gethostname

from fastapi import FastAPI

from tmi_advertiser.common.middleware import register_middleware
from tmi_advertiser.core.errors import register_error_handlers
from tmi_advertiser.modules.accounts.router import auth_router
from tmi_advertiser.modules.ads.advertiser import router as advertiser_router


def create_app() -> FastAPI:
    app = FastAPI(title="TMI API · advertiser")
    register_error_handlers(app)
    register_middleware(app)
    app.include_router(auth_router)
    app.include_router(advertiser_router)

    @app.get("/api/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "server": gethostname()}

    return app


app = create_app()
