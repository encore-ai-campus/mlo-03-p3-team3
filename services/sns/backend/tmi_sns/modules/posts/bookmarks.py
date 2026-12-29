"""북마크 (BE-BMK-01). 본인만 보고, 원본이 지워지거나 차단 관계가 되면 목록에서 빠진다."""

from uuid import UUID

from sqlalchemy import delete, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from tmi_sns.core.pagination import older_than, split_page
from tmi_sns.modules.accounts.models import User
from tmi_sns.modules.ads import ad_posts
from tmi_sns.modules.posts.events import record_bookmark
from tmi_sns.modules.posts.models import Bookmark, Post
from tmi_sns.modules.posts.schemas import PostPage
from tmi_sns.modules.posts.service import to_summaries, visible_post
from tmi_sns.modules.social.service import blocked_user_ids


def add(db: Session, post_id: int, user: User, impression_id: UUID | None = None) -> None:
    post = visible_post(db, post_id, user)
    if db.get(Bookmark, (user.id, post.id)) is not None:
        return
    db.add(Bookmark(user_id=user.id, post_id=post.id))
    try:
        db.flush()  # 북마크 행을 먼저 잠가야 이벤트 순서가 저장·해제 순서와 같다.
        record_bookmark(db, "bookmark.added", user.id, post.id, impression_id)
        db.commit()
    except IntegrityError:
        db.rollback()


def remove(db: Session, post_id: int, user: User) -> None:
    # 원본이 지워졌어도 북마크는 뺄 수 있어야 하므로 글 상태를 보지 않는다.
    result = db.execute(
        delete(Bookmark).where(Bookmark.user_id == user.id, Bookmark.post_id == post_id)
    )
    if result.rowcount:
        record_bookmark(db, "bookmark.removed", user.id, post_id)
    db.commit()


def my_bookmarks(db: Session, user: User, limit: int, cursor: str | None) -> PostPage:
    """저장한 순서(최근 저장 먼저). 커서는 북마크 시각과 글 id로 만든다."""
    stmt = (
        select(Post, Bookmark.created_at)
        .join(Bookmark, Bookmark.post_id == Post.id)
        .where(
            Bookmark.user_id == user.id,
            or_(
                Post.status == "active",
                (Post.status == "hidden") & (Post.author_id == user.id),
                (Post.status == "ad") & ad_posts.is_open(),
            ),
        )
    )
    hidden = blocked_user_ids(db, user.id)
    if hidden:
        stmt = stmt.where(or_(Post.author_id.is_(None), Post.author_id.notin_(hidden)))
    condition = older_than(Bookmark.created_at, Bookmark.post_id, cursor)
    if condition is not None:
        stmt = stmt.where(condition)
    rows = list(
        db.execute(
            stmt.order_by(Bookmark.created_at.desc(), Bookmark.post_id.desc()).limit(limit + 1)
        ).unique()
    )
    page, next_cursor = split_page(rows, limit, key=lambda row: (row[1], row[0].id))
    return PostPage(items=to_summaries(db, [row[0] for row in page], user), next_cursor=next_cursor)
