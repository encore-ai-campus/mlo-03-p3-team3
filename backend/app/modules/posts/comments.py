"""댓글 (BE-CMT-01–04). 글을 볼 수 있어야 댓글도 보고 쓸 수 있다."""

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session
from sqlalchemy.sql import Select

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


def _reply_counts(db: Session, ids: list[int], hidden_authors: set[int]) -> dict[int, int]:
    """원댓글별 답글 수. 삭제한 답글과 차단 관계 작성자의 답글은 목록처럼 세지 않는다."""
    if not ids:
        return {}
    stmt = (
        select(Comment.parent_id, func.count())
        .where(Comment.parent_id.in_(ids), Comment.status != "deleted")
        .group_by(Comment.parent_id)
    )
    if hidden_authors:
        stmt = stmt.where(Comment.author_id.notin_(hidden_authors))
    return dict(db.execute(stmt).all())


def respond(db: Session, comment: Comment, viewer: User) -> CommentResponse:
    """댓글 하나의 응답. 원댓글이면 답글 수를 함께 센다."""
    counts = {}
    if comment.parent_id is None:
        counts = _reply_counts(db, [comment.id], blocked_user_ids(db, viewer.id))
    return to_response(comment, viewer, counts.get(comment.id, 0))


def to_response(comment: Comment, viewer: User | None, reply_count: int = 0) -> CommentResponse:
    is_mine = viewer is not None and comment.author_id == viewer.id
    # 삭제 댓글은 누구에게나, 숨김 댓글은 작성자 외에게 자리만 보여 준다.
    placeholder = comment.status == "deleted" or (comment.status == "hidden" and not is_mine)
    return CommentResponse(
        id=comment.id,
        status=comment.status,
        content=None if placeholder else comment.content,
        author=None if placeholder else author_summary(comment.author),
        is_mine=is_mine,
        parent_id=comment.parent_id,
        reply_count=reply_count,
        created_at=comment.created_at,
        updated_at=comment.updated_at,
    )


def _reply_target(db: Session, post: Post, reply_to_id: int, user: User) -> tuple[Comment, Comment]:
    """답글을 받을 댓글과 그 원댓글. 볼 수 없으면 404, 지웠거나 숨긴 댓글이면 409."""
    target = db.get(Comment, reply_to_id)
    if target is None or target.post_id != post.id:
        raise comment_not_found()
    root = target if target.parent_id is None else db.get(Comment, target.parent_id)
    if {target.author_id, root.author_id} & blocked_user_ids(db, user.id):
        raise comment_not_found()
    if target.status != "active" or root.status != "active":
        raise invalid_state("삭제되거나 숨김 처리된 댓글에는 답글을 달 수 없습니다.")
    return target, root


def create_comment(
    db: Session, post_id: int, user: User, content: str, reply_to_id: int | None = None
) -> Comment:
    post = visible_post(db, post_id, user)
    if post.status != "active":
        raise invalid_state("숨김 처리된 글에는 댓글을 달 수 없습니다.")

    target = root = None
    if reply_to_id is not None:
        target, root = _reply_target(db, post, reply_to_id, user)

    comment = Comment(
        post_id=post.id, author_id=user.id, content=content, parent_id=root.id if root else None
    )
    db.add(comment)
    db.execute(update(Post).where(Post.id == post.id).values(comment_count=Post.comment_count + 1))
    db.flush()
    write_event(
        db,
        "comment.created",
        "comment",
        comment.id,
        {
            "comment_id": comment.id,
            "post_id": post.id,
            "author_id": user.id,
            "parent_id": comment.parent_id,
        },
    )
    if target is not None:
        notify(
            db,
            recipient_id=target.author_id,
            actor_id=user.id,
            type_="reply",
            target_type="post",
            target_id=post.id,
            group_key=f"reply:comment:{root.id}",
        )
    # 한 사람에게 하나만, 답글 → 언급 → 댓글 순으로 보낸다. 답글 달기는 상대를 자동으로 태그한다.
    replied_to = target.author_id if target else None
    mentioned = notify_mentions(
        db,
        actor_id=user.id,
        text=content,
        post_id=post.id,
        post_author_id=post.author_id,
        source=f"comment:{comment.id}",
        exclude=replied_to,
    )
    if post.author_id != replied_to and post.author_id not in mentioned:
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
    """원댓글만 오래된 순으로 준다. 답글은 reply_count로 알리고 list_replies로 읽는다."""
    post = visible_post(db, post_id, viewer)
    stmt = select(Comment).where(Comment.post_id == post.id, Comment.parent_id.is_(None))
    return _page(db, stmt, viewer, limit, cursor)


def list_replies(
    db: Session, comment_id: int, viewer: User | None, limit: int, cursor: str | None
) -> CommentPage:
    """원댓글 하나의 답글을 오래된 순으로 준다. 원댓글을 지웠어도 남은 답글은 보인다."""
    root = db.get(Comment, comment_id)
    if root is None or root.parent_id is not None:
        raise comment_not_found()
    visible_post(db, root.post_id, viewer)
    if root.author_id in blocked_user_ids(db, viewer.id if viewer else None):
        raise comment_not_found()
    stmt = select(Comment).where(Comment.parent_id == root.id, Comment.status != "deleted")
    return _page(db, stmt, viewer, limit, cursor)


def _page(
    db: Session, stmt: Select, viewer: User | None, limit: int, cursor: str | None
) -> CommentPage:
    """차단 관계 작성자의 댓글은 자리도 남기지 않고 뺀다."""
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
    counts = _reply_counts(db, [c.id for c in page if c.parent_id is None], hidden)
    items = [to_response(c, viewer, counts.get(c.id, 0)) for c in page]
    return CommentPage(items=items, next_cursor=next_cursor)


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
