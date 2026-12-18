from socket import gethostname

from fastapi import FastAPI

from app.common.middleware import register_middleware
from app.core.errors import register_error_handlers
from app.modules.accounts.router import router as accounts_router
from app.modules.admin.router import router as admin_router
from app.modules.feed.router import router as feed_router
from app.modules.moderation.router import router as moderation_router
from app.modules.posts.router import comments_router, tags_router
from app.modules.posts.router import router as posts_router
from app.modules.search.router import router as search_router
from app.modules.social.router import router as social_router

app = FastAPI(title="TMI API")
register_error_handlers(app)
register_middleware(app)

app.include_router(accounts_router)
app.include_router(admin_router)
app.include_router(moderation_router)
app.include_router(posts_router)
app.include_router(social_router)
app.include_router(comments_router)
app.include_router(tags_router)
app.include_router(feed_router)
app.include_router(search_router)


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok", "server": gethostname()}
