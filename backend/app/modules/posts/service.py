from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.common.outbox import write_event
from app.common.schemas import UserSummary
from app.core.errors import AppError, forbidden, not_found
from app.core.pagination import older_than, split_page
from app.db.base import utcnow
from app.modules.accounts.models import User
from app.modules.posts.models import Post
from app.modules.posts.schemas import PostCreate, PostDetail, PostPage, PostSummary, PostUpdate
from app.modules.social.service import blocked_user_ids, is_blocked_between

EXCERPT_LENGTH = 120


def post_not_found() -> AppError:
    return not_found("게시글을 찾을 수 없습니다.")


def _author(post: Post) -> UserSummary | None:
    if post.author is None:
        return None
    return UserSummary(handle=post.author.handle, nickname=post.author.profile.nickname)


def to_detail(post: Post, viewer: User | None) -> PostDetail:
    return PostDetail(
        id=post.id,
        title=post.title,
        content=post.content,
        author=_author(post),
        like_count=post.like_count,
        comment_count=post.comment_count,
        is_mine=viewer is not None and post.author_id == viewer.id,
        status=post.status,
        created_at=post.created_at,
        updated_at=post.updated_at,
    )


def to_summary(post: Post) -> PostSummary:
    excerpt = post.content
    if len(excerpt) > EXCERPT_LENGTH:
        excerpt = excerpt[:EXCERPT_LENGTH] + "…"
    return PostSummary(
        id=post.id,
        title=post.title,
        excerpt=excerpt,
        author=_author(post),
        like_count=post.like_count,
        comment_count=post.comment_count,
        created_at=post.created_at,
        updated_at=post.updated_at,
    )


def _visible_post(db: Session, post_id: int, viewer: User | None, lock: bool = False) -> Post:
    """deleted는 누구에게나, hidden은 작성자 외에게, 차단 관계면 서로에게 404."""
    post = db.get(Post, post_id, with_for_update=lock)
    if post is None or post.status == "deleted":
        raise post_not_found()
    is_author = viewer is not None and post.author_id == viewer.id
    if post.status == "hidden" and not is_author:
        raise post_not_found()
    if (
        viewer is not None
        and post.author_id is not None
        and not is_author
        and is_blocked_between(db, viewer.id, post.author_id)
    ):
        raise post_not_found()
    return post


def _owned_post(db: Session, post_id: int, user: User) -> Post:
    post = _visible_post(db, post_id, user, lock=True)
    if post.author_id != user.id:
        raise forbidden("본인이 쓴 글만 바꿀 수 있습니다.")
    return post


def create_post(db: Session, author: User, payload: PostCreate) -> Post:
    post = Post(author_id=author.id, title=payload.title, content=payload.content)
    db.add(post)
    db.flush()
    write_event(db, "post.created", "post", post.id, {"post_id": post.id, "author_id": author.id})
    db.commit()
    db.refresh(post)
    return post


def get_post(db: Session, post_id: int, viewer: User | None) -> Post:
    return _visible_post(db, post_id, viewer)


def update_post(db: Session, post_id: int, user: User, payload: PostUpdate) -> Post:
    post = _owned_post(db, post_id, user)
    if post.status == "hidden":
        raise AppError(409, "INVALID_STATE", "숨김 처리된 글은 수정할 수 없습니다.")

    if "title" in payload:
        post.title = payload["title"]
    if "content" in payload:
        post.content = payload["content"]
    post.version += 1
    write_event(db, "post.updated", "post", post.id, {"post_id": post.id, "version": post.version})
    db.commit()
    db.refresh(post)
    return post


def delete_post(db: Session, post_id: int, user: User) -> None:
    """물리 삭제 대신 status=deleted. 숨김 글도 작성자는 지울 수 있다."""
    post = _owned_post(db, post_id, user)
    post.status = "deleted"
    post.deleted_at = utcnow()
    write_event(db, "post.deleted", "post", post.id, {"post_id": post.id})
    db.commit()


def list_latest(db: Session, viewer: User | None, limit: int, cursor: str | None) -> PostPage:
    """공개(active) 글 최신순. 차단 관계인 작성자의 글은 뺀다."""
    stmt = select(Post).where(Post.status == "active")
    hidden = blocked_user_ids(db, viewer.id if viewer else None)
    if hidden:
        # NOT IN은 NULL을 거르므로, 작성자가 없는 예전 글은 따로 남긴다.
        stmt = stmt.where(or_(Post.author_id.is_(None), Post.author_id.notin_(hidden)))
    condition = older_than(Post.created_at, Post.id, cursor)
    if condition is not None:
        stmt = stmt.where(condition)
    rows = list(
        db.scalars(stmt.order_by(Post.created_at.desc(), Post.id.desc()).limit(limit + 1)).unique()
    )
    page, next_cursor = split_page(rows, limit, key=lambda post: (post.created_at, post.id))
    return PostPage(items=[to_summary(post) for post in page], next_cursor=next_cursor)
