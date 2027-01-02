"""글·댓글·북마크·리포스트 이벤트 (docs/design/event-log.md).

받는 쪽(검색 색인, MongoDB)이 MariaDB를 다시 읽지 않도록 바뀐 뒤의 내용 전체를 담는다.
대상 행을 잠근 뒤에 호출해야 이벤트 번호 순서가 실제로 바뀐 순서와 같다.
"""

from uuid import UUID

from pydantic import BaseModel, ConfigDict
from sqlalchemy.orm import Session

from tmi_sns.common.outbox import write_event
from tmi_sns.common.schemas import UtcTimestamp
from tmi_sns.modules.posts.models import Comment, Post
from tmi_sns.modules.posts.tags import tags_by_post

SCHEMA_VERSION = 2  # 1은 번호만 담았다.


class Payload(BaseModel):
    model_config = ConfigDict(extra="forbid")


class PostPayload(Payload):
    """status가 active가 아니면 title·content는 null, tags는 빈 목록."""

    post_id: int
    author_id: int
    status: str
    version: int
    title: str | None
    content: str | None
    tags: list[str]
    created_at: UtcTimestamp
    updated_at: UtcTimestamp


class CommentPayload(Payload):
    """parent_id는 원댓글이면 null, 답글이면 늘 원댓글 번호. active가 아니면 content는 null."""

    comment_id: int
    post_id: int
    parent_id: int | None
    author_id: int
    status: str
    version: int
    content: str | None
    created_at: UtcTimestamp
    updated_at: UtcTimestamp


class CommentCreatedPayload(CommentPayload):
    """impression_id는 댓글을 쓴 글이 그때 보이던 노출. 화면이 보낸 값이라 확인하고 쓴다."""

    impression_id: UUID | None = None


class BookmarkPayload(Payload):
    user_id: int
    post_id: int


class BookmarkAddedPayload(BookmarkPayload):
    impression_id: UUID | None = None


class RepostPayload(Payload):
    user_id: int
    post_id: int


class RepostAddedPayload(RepostPayload):
    impression_id: UUID | None = None


def seen(impression_id: UUID | None) -> dict[str, str]:
    """번호가 없으면 빈 값도 넣지 않는다. 형식이 바뀌기 전의 컨슈머가 격리한다."""
    return {"impression_id": str(impression_id)} if impression_id else {}


def record_post(db: Session, event_type: str, post: Post, tags: list[str] | None = None) -> None:
    """tags는 방금 계산한 값이 있을 때만 넘긴다. 없으면 DB에서 읽는다."""
    db.flush()  # 수정 시각은 저장할 때 정해진다.
    active = post.status == "active"
    if active and tags is None:
        tags = tags_by_post(db, [post.id], latest=True).get(post.id, [])
    payload = PostPayload(
        post_id=post.id,
        author_id=post.author_id,
        status=post.status,
        version=post.version,
        title=post.title if active else None,
        content=post.content if active else None,
        tags=tags if active else [],
        created_at=post.created_at,
        updated_at=post.updated_at,
    )
    write_event(db, event_type, "post", post.id, payload.model_dump(), SCHEMA_VERSION)


def record_comment(
    db: Session, event_type: str, comment: Comment, impression_id: UUID | None = None
) -> None:
    db.flush()
    payload = CommentPayload(
        comment_id=comment.id,
        post_id=comment.post_id,
        parent_id=comment.parent_id,
        author_id=comment.author_id,
        status=comment.status,
        version=comment.version,
        content=comment.content if comment.status == "active" else None,
        created_at=comment.created_at,
        updated_at=comment.updated_at,
    )
    body = payload.model_dump() | seen(impression_id)
    write_event(db, event_type, "comment", comment.id, body, SCHEMA_VERSION)


def record_bookmark(
    db: Session, event_type: str, user_id: int, post_id: int, impression_id: UUID | None = None
) -> None:
    payload = BookmarkPayload(user_id=user_id, post_id=post_id)
    write_event(db, event_type, "post", post_id, payload.model_dump() | seen(impression_id))


def record_repost(
    db: Session, event_type: str, user_id: int, post_id: int, impression_id: UUID | None = None
) -> None:
    payload = RepostPayload(user_id=user_id, post_id=post_id)
    write_event(db, event_type, "post", post_id, payload.model_dump() | seen(impression_id))
