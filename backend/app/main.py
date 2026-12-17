from socket import gethostname

from fastapi import FastAPI

from app.modules.posts.router import router as posts_router

app = FastAPI()
app.include_router(posts_router)


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok", "server": gethostname()}
