from sqlalchemy import delete
from sqlalchemy.orm import Session

from app.modules.posts.models import Post
from app.modules.posts.schemas import PostCreate, PostCreated, PostResponse, PostUpdate


def create_post(db: Session, payload: PostCreate) -> PostCreated:
    with db.begin():
        post = Post(title=payload.title, content=payload.content)
        db.add(post)
        db.flush()
        return PostCreated(id=post.id, title=post.title, content=post.content)


def update_post(db: Session, post_id: int, payload: PostUpdate) -> PostResponse | None:
    with db.begin():
        post = db.get(Post, post_id, with_for_update=True)
        if post is None:
            return None

        if "title" in payload:
            post.title = payload["title"]
        if "content" in payload:
            post.content = payload["content"]

        return PostResponse(id=post.id, title=post.title, content=post.content)


def delete_post(db: Session, post_id: int) -> bool:
    with db.begin():
        result = db.execute(delete(Post).where(Post.id == post_id))
        return result.rowcount == 1
