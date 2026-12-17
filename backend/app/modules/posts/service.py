from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.posts.models import Post
from app.modules.posts.schemas import PostCreate, PostCreated, PostResponse


def list_posts(db: Session) -> list[PostResponse]:
    query = select(Post).order_by(Post.id.desc()).limit(50)
    return [PostResponse.model_validate(post) for post in db.scalars(query)]


def create_post(db: Session, payload: PostCreate) -> PostCreated:
    with db.begin():
        post = Post(title=payload.title, content=payload.content)
        db.add(post)
        db.flush()
        return PostCreated(id=post.id, title=post.title, content=post.content)
