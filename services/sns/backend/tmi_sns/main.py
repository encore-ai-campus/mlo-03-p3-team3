from contextlib import asynccontextmanager
from socket import gethostname

from fastapi import FastAPI, Response
from fastapi.staticfiles import StaticFiles

from tmi_sns.common import event_log
from tmi_sns.common.middleware import register_middleware
from tmi_sns.common.peers import peers
from tmi_sns.core.config import settings
from tmi_sns.core.errors import register_error_handlers
from tmi_sns.db import elasticsearch
from tmi_sns.modules.accounts.router import auth_router
from tmi_sns.modules.accounts.router import router as accounts_router
from tmi_sns.modules.ads.router import router as ads_router
from tmi_sns.modules.chat.router import router as chat_router
from tmi_sns.modules.chat.router import ws_router as chat_ws_router
from tmi_sns.modules.events.router import router as events_router
from tmi_sns.modules.feed.router import me_router as feed_me_router
from tmi_sns.modules.feed.router import router as feed_router
from tmi_sns.modules.media.router import router as media_router
from tmi_sns.modules.moderation.router import router as moderation_router
from tmi_sns.modules.notifications.router import router as notifications_router
from tmi_sns.modules.posts.router import bookmarks_router, comments_router, tags_router
from tmi_sns.modules.posts.router import router as posts_router
from tmi_sns.modules.search.router import router as search_router
from tmi_sns.modules.social.router import router as social_router


@asynccontextmanager
async def lifespan(app: FastAPI):
    peers.open()
    try:
        if settings.search_backend == "elasticsearch":
            with elasticsearch.connect(
                settings.elasticsearch_post_index, timeout=settings.elasticsearch_timeout_seconds
            ) as client:
                yield {"post_search": client}
        else:
            yield {}
    finally:
        peers.close()
        event_log.close()


class PublicFiles(StaticFiles):
    async def get_response(self, path, scope):
        # 개발용 공개 볼륨에 채팅 파일이 섞인 경우에도 내려주지 않는다.
        if path.split("/", 1)[0].casefold() == "chat" or "%" in path:
            return Response(status_code=404)
        return await super().get_response(path, scope)


def create_app() -> FastAPI:
    app = FastAPI(title="TMI API · sns", lifespan=lifespan)
    register_error_handlers(app)
    register_middleware(app)
    app.include_router(auth_router)

    for router in (
        accounts_router,
        moderation_router,
        posts_router,
        social_router,
        comments_router,
        tags_router,
        feed_router,
        feed_me_router,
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

    if settings.storage_backend == "s3":
        from tmi_sns.modules.media.delivery import public_media

        app.add_api_route(
            "/media/{key:path}", public_media, methods=["GET", "HEAD"], include_in_schema=False
        )
    elif settings.media_serve_local and settings.media_root:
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
