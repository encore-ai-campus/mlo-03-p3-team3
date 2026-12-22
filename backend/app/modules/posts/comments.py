"""댓글 (BE-CMT-01–04). 글을 볼 수 있어야 댓글도 보고 쓸 수 있다."""

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.common.outbox import write_event
from app.core.errors import AppError, forbidden, not_found
from app.core.pagination import newer_than, split_page
from app.db.base import utcnow
from app.modules.accounts.models import User
from app.modules.notifications.mentions import notify_mentions
from app.modules.notifications.service import notify
from app.modules.posts.models import Comment, Post
from app.modules.posts.schemas import CommentPage, CommentResponse
from app.modules.posts.service import author_summary, invalid_state, visible_post
from app.modules.social.service import blocked_user_ids


def comment_not_found() -> AppError:
    return not_found("댓글을 찾을 수 없습니다.")


def to_response(comment: Comment, viewer: User | None) -> CommentResponse:
    is_mine = viewer is not None and comment.author_id == viewer.id
    # 삭제 댓글은 누구에게나, 숨김 댓글은 작성자 외에게 자리만 보여 준다.
    placeholder = comment.status == "deleted" or (comment.status == "hidden" and not is_mine)
    return CommentResponse(
        id=comment.id,
        status=comment.status,
        content=None if placeholder else comment.content,
        author=None if placeholder else author_summary(comment.author),
        is_mine=is_mine,
        created_at=comment.created_at,
        updated_at=comment.updated_at,
    )


def create_comment(db: Session, post_id: int, user: User, content: str) -> Comment:
    post = visible_post(db, post_id, user)
    if post.status != "active":
        raise invalid_state("숨김 처리된 글에는 댓글을 달 수 없습니다.")

    comment = Comment(post_id=post.id, author_id=user.id, content=content)
    db.add(comment)
    db.execute(update(Post).where(Post.id == post.id).values(comment_count=Post.comment_count + 1))
    db.flush()
    write_event(
        db,
        "comment.created",
        "comment",
        comment.id,
        {"comment_id": comment.id, "post_id": post.id, "author_id": user.id},
    )
    mentioned = notify_mentions(
        db,
        actor_id=user.id,
        text=content,
        post_id=post.id,
        post_author_id=post.author_id,
        source=f"comment:{comment.id}",
    )
    # 언급 알림을 받은 글 작성자에게 댓글 알림을 또 보내지 않는다.
    if post.author_id not in mentioned:
        notify(
            db,
            recipient_id=post.author_id,
            actor_id=user.id,
            type_="comment",
            target_type="post",
            target_id=post.id,
            group_key=f"comment:post:{post.id}",
        )
    db.commit()
    db.refresh(comment)
    return comment


def list_comments(
    db: Session, post_id: int, viewer: User | None, limit: int, cursor: str | None
) -> CommentPage:
    """오래된 순. 차단 관계 작성자의 댓글은 자리도 남기지 않고 뺀다."""
    post = visible_post(db, post_id, viewer)
    stmt = select(Comment).where(Comment.post_id == post.id)
    hidden = blocked_user_ids(db, viewer.id if viewer else None)
    if hidden:
        stmt = stmt.where(Comment.author_id.notin_(hidden))
    condition = newer_than(Comment.created_at, Comment.id, cursor)
    if condition is not None:
        stmt = stmt.where(condition)
    rows = list(
        db.scalars(
            stmt.order_by(Comment.created_at.asc(), Comment.id.asc()).limit(limit + 1)
        ).unique()
    )
    page, next_cursor = split_page(rows, limit, key=lambda c: (c.created_at, c.id))
    return CommentPage(items=[to_response(c, viewer) for c in page], next_cursor=next_cursor)


def _owned_comment(db: Session, comment_id: int, user: User) -> Comment:
    comment = db.get(Comment, comment_id, with_for_update=True)
    if comment is None or comment.status == "deleted":
        raise comment_not_found()
    if comment.author_id != user.id:
        if comment.status == "hidden":
            raise comment_not_found()
        raise forbidden("본인이 쓴 댓글만 바꿀 수 있습니다.")
    # 글이 지워졌거나 볼 수 없으면 댓글도 없는 것으로 본다.
    visible_post(db, comment.post_id, user)
    return comment


def update_comment(db: Session, comment_id: int, user: User, content: str) -> Comment:
    comment = _owned_comment(db, comment_id, user)
    if comment.status == "hidden":
        raise invalid_state("숨김 처리된 댓글은 수정할 수 없습니다.")
    previous, comment.content = comment.content, content
    comment.version += 1
    write_event(
        db,
        "comment.updated",
        "comment",
        comment.id,
        {"comment_id": comment.id, "version": comment.version},
    )
    post = db.get(Post, comment.post_id)
    notify_mentions(
        db,
        actor_id=user.id,
        text=content,
        previous=previous,
        post_id=post.id,
        post_author_id=post.author_id,
        source=f"comment:{comment.id}",
    )
    db.commit()
    db.refresh(comment)
    return comment


def delete_comment(db: Session, comment_id: int, user: User) -> None:
    comment = _owned_comment(db, comment_id, user)
    comment.status = "deleted"
    comment.deleted_at = utcnow()
    db.execute(
        update(Post).where(Post.id == comment.post_id).values(comment_count=Post.comment_count - 1)
    )
    write_event(
        db,
        "comment.deleted",
        "comment",
        comment.id,
        {"comment_id": comment.id, "post_id": comment.post_id},
    )
    db.commit()
