from fastapi import APIRouter, Response, status

from tmi_sns.common.deps import ActiveUser, CurrentUser, Db, OptionalUser
from tmi_sns.common.ratelimit import limiter
from tmi_sns.core.errors import AppError
from tmi_sns.core.pagination import DEFAULT_LIMIT, Limit
from tmi_sns.modules.posts import bookmarks, comments, hidden, reposts, service
from tmi_sns.modules.posts.schemas import (
    CommentCreate,
    CommentPage,
    CommentResponse,
    CommentUpdate,
    PostCreate,
    PostCreated,
    PostDetail,
    PostPage,
    PostUpdate,
    Reaction,
)

router = APIRouter(prefix="/api/posts", tags=["posts"])
comments_router = APIRouter(prefix="/api/comments", tags=["comments"])
tags_router = APIRouter(prefix="/api/tags", tags=["tags"])
bookmarks_router = APIRouter(prefix="/api/me", tags=["bookmarks"])

NO_CONTENT = {"status_code": status.HTTP_204_NO_CONTENT, "response_class": Response}

# 빈도 제한 (API 공통 규칙 §1.6): 게시물 회원별 1분 5건, 댓글 1분 20건
POST_CREATE_LIMIT = 5
COMMENT_CREATE_LIMIT = 20
CREATE_WINDOW = 60


# ---- 게시물 ----


@router.post("", response_model=PostCreated, status_code=status.HTTP_201_CREATED)
def write_post(payload: PostCreate, user: ActiveUser, db: Db) -> PostCreated:
    limiter.consume(f"post-create:{user.id}", POST_CREATE_LIMIT, CREATE_WINDOW)
    post = service.create_post(db, user, payload)
    return PostCreated(**service.to_detail(db, post, user).model_dump())


@router.get("", response_model=PostPage)
def list_posts(
    viewer: OptionalUser, db: Db, limit: Limit = DEFAULT_LIMIT, cursor: str | None = None
) -> PostPage:
    return service.list_latest(db, viewer, limit, cursor)


@router.get("/{post_id}", response_model=PostDetail)
def read_post(post_id: int, viewer: OptionalUser, db: Db) -> PostDetail:
    return service.to_detail(db, service.get_post(db, post_id, viewer), viewer)


@router.patch("/{post_id}", response_model=PostDetail)
def edit_post(post_id: int, payload: PostUpdate, user: ActiveUser, db: Db) -> PostDetail:
    if not payload:
        raise AppError(422, "VALIDATION_ERROR", "수정할 제목·본문·태그를 입력해 주세요.")
    return service.to_detail(db, service.update_post(db, post_id, user, payload), user)


@router.delete("/{post_id}", **NO_CONTENT)
def remove_post(post_id: int, user: ActiveUser, db: Db) -> None:
    service.delete_post(db, post_id, user)


# ---- 좋아요 ----


@router.put("/{post_id}/like", **NO_CONTENT)
def like_post(post_id: int, user: ActiveUser, db: Db, seen: Reaction | None = None) -> None:
    service.like(db, post_id, user, seen and seen.impression_id)


@router.delete("/{post_id}/like", **NO_CONTENT)
def unlike_post(post_id: int, user: CurrentUser, db: Db) -> None:
    # 취소는 정지 회원에게도 허용한다.
    service.unlike(db, post_id, user)


# ---- 북마크 (BE-BMK-01) ----


@router.put("/{post_id}/bookmark", **NO_CONTENT)
def bookmark_post(post_id: int, user: CurrentUser, db: Db, seen: Reaction | None = None) -> None:
    bookmarks.add(db, post_id, user, seen and seen.impression_id)


@router.delete("/{post_id}/bookmark", **NO_CONTENT)
def unbookmark_post(post_id: int, user: CurrentUser, db: Db) -> None:
    bookmarks.remove(db, post_id, user)


# ---- 리포스트 (#729) ----


@router.put("/{post_id}/repost", **NO_CONTENT)
def repost(post_id: int, user: ActiveUser, db: Db, seen: Reaction | None = None) -> None:
    reposts.add(db, post_id, user, seen and seen.impression_id)


@router.delete("/{post_id}/repost", **NO_CONTENT)
def undo_repost(post_id: int, user: CurrentUser, db: Db) -> None:
    reposts.remove(db, post_id, user)


# ---- 관심 없음 (REC-F3) ----


@router.put("/{post_id}/hide", **NO_CONTENT)
def hide_post(post_id: int, user: CurrentUser, db: Db, seen: Reaction | None = None) -> None:
    hidden.hide(db, post_id, user, seen and seen.impression_id)


@router.delete("/{post_id}/hide", **NO_CONTENT)
def restore_post(post_id: int, user: CurrentUser, db: Db) -> None:
    hidden.restore(db, post_id, user)


@bookmarks_router.get("/bookmarks", response_model=PostPage)
def list_my_bookmarks(
    user: CurrentUser, db: Db, limit: Limit = DEFAULT_LIMIT, cursor: str | None = None
) -> PostPage:
    return bookmarks.my_bookmarks(db, user, limit, cursor)


# ---- 댓글 ----


@router.post(
    "/{post_id}/comments", response_model=CommentResponse, status_code=status.HTTP_201_CREATED
)
def write_comment(post_id: int, payload: CommentCreate, user: ActiveUser, db: Db):
    limiter.consume(f"comment-create:{user.id}", COMMENT_CREATE_LIMIT, CREATE_WINDOW)
    comment = comments.create_comment(
        db, post_id, user, payload.content, payload.reply_to_id, payload.impression_id
    )
    return comments.to_response(comment, user)


@router.get("/{post_id}/comments", response_model=CommentPage)
def list_comments(
    post_id: int,
    viewer: OptionalUser,
    db: Db,
    limit: Limit = DEFAULT_LIMIT,
    cursor: str | None = None,
) -> CommentPage:
    return comments.list_comments(db, post_id, viewer, limit, cursor)


@comments_router.get("/{comment_id}/replies", response_model=CommentPage)
def list_replies(
    comment_id: int,
    viewer: OptionalUser,
    db: Db,
    limit: Limit = DEFAULT_LIMIT,
    cursor: str | None = None,
) -> CommentPage:
    return comments.list_replies(db, comment_id, viewer, limit, cursor)


@comments_router.patch("/{comment_id}", response_model=CommentResponse)
def edit_comment(comment_id: int, payload: CommentUpdate, user: ActiveUser, db: Db):
    return comments.respond(
        db, comments.update_comment(db, comment_id, user, payload.content), user
    )


@comments_router.delete("/{comment_id}", **NO_CONTENT)
def remove_comment(comment_id: int, user: ActiveUser, db: Db) -> None:
    comments.delete_comment(db, comment_id, user)


# ---- 태그 ----


@tags_router.get("/{name}/posts", response_model=PostPage)
def list_tag_posts(
    name: str,
    viewer: OptionalUser,
    db: Db,
    limit: Limit = DEFAULT_LIMIT,
    cursor: str | None = None,
) -> PostPage:
    return service.posts_by_tag(db, name, viewer, limit, cursor)
