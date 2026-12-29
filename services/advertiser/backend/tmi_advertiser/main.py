from socket import gethostname

from fastapi import FastAPI, Response
from fastapi.staticfiles import StaticFiles

from tmi_advertiser.common.middleware import register_middleware
from tmi_advertiser.core.config import settings
from tmi_advertiser.core.errors import register_error_handlers
from tmi_advertiser.modules.accounts.router import auth_router
from tmi_advertiser.modules.ads.advertiser import router as advertiser_router
from tmi_advertiser.modules.ads.billing import router as billing_router
from tmi_advertiser.modules.ads.editing import router as editing_router
from tmi_advertiser.modules.ads.link_preview import router as link_preview_router


class PublicFiles(StaticFiles):
    async def get_response(self, path, scope):
        # 개발용 공개 볼륨에 채팅 파일이 섞인 경우에도 내려주지 않는다.
        if path.split("/", 1)[0].casefold() == "chat" or "%" in path:
            return Response(status_code=404)
        return await super().get_response(path, scope)


def create_app() -> FastAPI:
    app = FastAPI(title="TMI API · advertiser")
    register_error_handlers(app)
    register_middleware(app)
    app.include_router(auth_router)
    # 심사 제출 주소가 /campaigns/{id}/{step}보다 먼저 맞아야 한다.
    app.include_router(editing_router)
    app.include_router(link_preview_router)
    app.include_router(billing_router)
    app.include_router(advertiser_router)

    if settings.storage_backend == "local" and settings.media_serve_local and settings.media_root:
        app.mount(
            settings.media_url_prefix.rstrip("/"),
            PublicFiles(directory=settings.media_root, check_dir=False),
            name="media",
        )

    @app.get("/api/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "server": gethostname()}

    return app


app = create_app()
