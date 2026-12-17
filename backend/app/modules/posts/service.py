from sqlalchemy.orm import Session

from app.modules.posts.models import Post
from app.modules.posts.schemas import PostCreate, PostCreated


def create_post(db: Session, payload: PostCreate) -> PostCreated:
    with db.begin():
        post = Post(title=payload.title, content=payload.content)
        db.add(post)
        db.flush()
        return PostCreated(id=post.id, title=post.title, content=post.content)
