from contextlib import asynccontextmanager
from socket import gethostname
from typing import Literal

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from app.common import event_log
from app.common.middleware import register_middleware
from app.core.config import settings
from app.core.errors import register_error_handlers
from app.db import elasticsearch
from app.modules.accounts.router import auth_router
from app.modules.accounts.router import router as accounts_router
from app.modules.admin.router import router as admin_router
from app.modules.ads.advertiser import router as advertiser_router
from app.modules.ads.router import router as ads_router
from app.modules.chat.router import router as chat_router
from app.modules.chat.router import ws_router as chat_ws_router
from app.modules.events.router import router as events_router
from app.modules.feed.router import router as feed_router
from app.modules.media.router import router as media_router
from app.modules.moderation.router import router as moderation_router
from app.modules.notifications.router import router as notifications_router
from app.modules.posts.router import bookmarks_router, comments_router, tags_router
from app.modules.posts.router import router as posts_router
from app.modules.search.router import router as search_router
from app.modules.social.router import router as social_router


@asynccontextmanager
async def lifespan(app: FastAPI):
    try:
        if settings.search_backend == "elasticsearch":
            with elasticsearch.connect(
                settings.elasticsearch_post_index, timeout=settings.elasticsearch_timeout_seconds
            ) as client:
                yield {"post_search": client}
        else:
            yield {}
    finally:
        event_log.close()


def create_app(surface: Literal["sns", "admin", "advertiser", "combined"]) -> FastAPI:
    sns = surface in {"sns", "combined"}
    app = FastAPI(title=f"TMI API · {surface}", lifespan=lifespan if sns else None)
    register_error_handlers(app)
    register_middleware(app)
    app.include_router(auth_router)

    if sns:
        for router in (
            accounts_router,
            moderation_router,
            posts_router,
            social_router,
            comments_router,
            tags_router,
            feed_router,
            events_router,
            ads_router,
            search_router,
            bookmarks_router,
            notifications_router,
            chat_router,
            chat_ws_router,
            media_router,
        ):
            app.include_router(router)
    if surface in {"admin", "combined"}:
        app.include_router(admin_router)
    if surface == "advertiser":
        app.include_router(advertiser_router)

    # 운영 환경에서 미디어는 Nginx가 제공한다.
    if surface != "advertiser" and settings.media_serve_local and settings.media_root:
        app.mount(
            settings.media_url_prefix.rstrip("/"),
            StaticFiles(directory=settings.media_root, check_dir=False),
            name="media",
        )

    @app.get("/api/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "server": gethostname()}

    return app
