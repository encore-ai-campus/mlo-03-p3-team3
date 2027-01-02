from uuid import UUID

from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.orm import Session
from sqlalchemy.sql import Select

from tmi_sns.common.outbox import write_event
from tmi_sns.common.schemas import UserSummary
from tmi_sns.core.errors import AppError, forbidden, not_found
from tmi_sns.core.pagination import encode_ids, older_than, split_page
from tmi_sns.db.base import utcnow
from tmi_sns.modules.accounts.models import User
from tmi_sns.modules.ads import ad_posts
from tmi_sns.modules.media import service as media_service
from tmi_sns.modules.media import storage as media_storage
from tmi_sns.modules.moderation.models import Action
from tmi_sns.modules.notifications.mentions import notify_mentions
from tmi_sns.modules.notifications.service import notify
from tmi_sns.modules.posts.events import record_post, seen
from tmi_sns.modules.posts.models import Bookmark, Hashtag, Post, PostHashtag, PostLike, Repost
from tmi_sns.modules.posts.schemas import PostCreate, PostDetail, PostPage, PostSummary, PostUpdate
from tmi_sns.modules.posts.tags import (
    add_post_tags,
    collect_tags,
    normalize_tag,
    replace_post_tags,
    tags_by_post,
)
from tmi_sns.modules.social.service import blocked_user_ids, is_blocked_between, summary

EXCERPT_LENGTH = 120
NEW_COUNT_MAX = 99


def post_not_found() -> AppError:
    return not_found("게시글을 찾을 수 없습니다.")


def invalid_state(detail: str) -> AppError:
    return AppError(409, "INVALID_STATE", detail)


def author_summary(user: User | None) -> UserSummary | None:
    if user is None:
        return None
    return summary(user)


# ---- 응답 변환 ----


def liked_post_ids(db: Session, viewer: User | None, post_ids: list[int]) -> set[int]:
    """목록의 liked_by_me를 IN 쿼리 한 번으로 구한다(BE-FEED-04)."""
    if viewer is None or not post_ids:
        return set()
    return set(
        db.scalars(
            select(PostLike.post_id).where(
                PostLike.user_id == viewer.id, PostLike.post_id.in_(post_ids)
            )
        )
    )


def bookmarked_post_ids(db: Session, viewer: User | None, post_ids: list[int]) -> set[int]:
    if viewer is None or not post_ids:
        return set()
    return set(
        db.scalars(
            select(Bookmark.post_id).where(
                Bookmark.user_id == viewer.id, Bookmark.post_id.in_(post_ids)
            )
        )
    )


def reposted_post_ids(db: Session, viewer: User | None, post_ids: list[int]) -> set[int]:
    if viewer is None or not post_ids:
        return set()
    return set(
        db.scalars(
            select(Repost.post_id).where(Repost.user_id == viewer.id, Repost.post_id.in_(post_ids))
        )
    )


def repost_counts(db: Session, post_ids: list[int]) -> dict[int, int]:
    if not post_ids:
        return {}
    rows = db.execute(
        select(Repost.post_id, func.count())
        .where(Repost.post_id.in_(post_ids))
        .group_by(Repost.post_id)
    )
    return {post_id: count for post_id, count in rows}


def edited_post_ids(db: Session, posts: list[Post]) -> set[int]:
    versions = {post.id: post.version for post in posts if post.version > 1}
    if not versions:
        return set()
    # 작성자 수정과 운영자 숨김·복원은 모두 버전을 올린다.
    moderation_counts = dict(
        db.execute(
            select(Action.target_id, func.count())
            .where(
                Action.target_type == "post",
                Action.target_id.in_(versions),
                Action.action_type.in_(("hide", "restore")),
            )
            .group_by(Action.target_id)
        ).all()
    )
    return {
        post_id
        for post_id, version in versions.items()
        if version > 1 + moderation_counts.get(post_id, 0)
    }


def to_detail(db: Session, post: Post, viewer: User | None) -> PostDetail:
    return PostDetail(
        id=post.id,
        title=post.title,
        content=post.content,
        author=author_summary(post.author),
        tags=tags_by_post(db, [post.id]).get(post.id, []),
        media=media_service.media_items(db, post.id, ad=post.status == "ad"),
        background_color=post.background_color,
        like_count=post.like_count,
        comment_count=post.comment_count,
        liked_by_me=post.id in liked_post_ids(db, viewer, [post.id]),
        bookmarked_by_me=post.id in bookmarked_post_ids(db, viewer, [post.id]),
        reposted_by_me=post.id in reposted_post_ids(db, viewer, [post.id]),
        repost_count=repost_counts(db, [post.id]).get(post.id, 0),
        is_mine=viewer is not None and post.author_id == viewer.id,
        status=post.status,
        is_edited=post.id in edited_post_ids(db, [post]),
        created_at=post.created_at,
        updated_at=post.updated_at,
    )


def to_summaries(db: Session, posts: list[Post], viewer: User | None) -> list[PostSummary]:
    ids = [post.id for post in posts]
    tags = tags_by_post(db, ids)
    liked = liked_post_ids(db, viewer, ids)
    bookmarked = bookmarked_post_ids(db, viewer, ids)
    reposted = reposted_post_ids(db, viewer, ids)
    reposts = repost_counts(db, ids)
    edited = edited_post_ids(db, posts)
    thumbnails = media_service.thumbnails(
        db, ids, [post.id for post in posts if post.status == "ad"]
    )
    items = []
    for post in posts:
        thumbnail_url, thumbnail_kind = thumbnails.get(post.id, (None, None))
        excerpt = post.content
        if len(excerpt) > EXCERPT_LENGTH:
            excerpt = excerpt[:EXCERPT_LENGTH] + "…"
        items.append(
            PostSummary(
                id=post.id,
                title=post.title,
                excerpt=excerpt,
                author=author_summary(post.author),
                tags=tags.get(post.id, []),
                thumbnail_url=thumbnail_url,
                thumbnail_kind=thumbnail_kind,
                background_color=post.background_color,
                like_count=post.like_count,
                comment_count=post.comment_count,
                liked_by_me=post.id in liked,
                bookmarked_by_me=post.id in bookmarked,
                reposted_by_me=post.id in reposted,
                repost_count=reposts.get(post.id, 0),
                status=post.status,
                is_edited=post.id in edited,
                created_at=post.created_at,
                updated_at=post.updated_at,
            )
        )
    return items


# ---- 볼 수 있는 글 ----


def visible_post(db: Session, post_id: int, viewer: User | None, lock: bool = False) -> Post:
    """deleted와 심사를 통과하지 않은 광고는 누구에게나, hidden은 작성자 외에게,
    차단 관계면 서로에게 404."""
    post = db.get(Post, post_id, with_for_update=lock)
    if post is None or post.status == "deleted":
        raise post_not_found()
    if post.status == "ad" and not db.scalar(
        select(Post.id).where(Post.id == post.id, ad_posts.is_open())
    ):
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


def lock_post(db: Session, post_id: int, user: User) -> Post:
    """좋아요·댓글처럼 글의 개수를 바꾸기 전에 부른다. 같은 글의 요청을 한 번에 하나씩 처리한다.

    좋아요나 댓글을 먼저 넣으면 외래 키가 글을 읽기 잠금으로 잡아, 개수를 올릴 때 서로를 기다리다
    실패한다. 잠그는 순서는 항상 글 → 댓글이다.
    """
    # 로그인 확인 때 정해진 읽기 시점을 버린다. 그대로 두면 기다리는 동안 바뀐 내용을 보지 못한다.
    db.commit()
    return visible_post(db, post_id, user, lock=True)


def _owned_post(db: Session, post_id: int, user: User) -> Post:
    post = lock_post(db, post_id, user)
    if post.author_id != user.id:
        raise forbidden("본인이 쓴 글만 바꿀 수 있습니다.")
    if post.status == "ad":
        raise invalid_state("광고는 광고주 사이트에서 바꿀 수 있습니다.")
    return post


def public_posts(viewer: User | None, hidden_authors: set[int]) -> Select:
    """공개(active) 글 조회의 출발점. 차단 관계 작성자를 뺀다."""
    stmt = select(Post).where(Post.status == "active")
    if hidden_authors:
        # NOT IN은 NULL을 거르므로, 작성자가 없는 예전 글은 따로 남긴다.
        stmt = stmt.where(or_(Post.author_id.is_(None), Post.author_id.notin_(hidden_authors)))
    return stmt


def page_of(
    db: Session, stmt: Select, viewer: User | None, limit: int, cursor: str | None
) -> PostPage:
    """최신순 커서 페이지. 피드·태그·작성 글 목록이 같이 쓴다."""
    condition = older_than(Post.created_at, Post.id, cursor)
    if condition is not None:
        stmt = stmt.where(condition)
    rows = list(
        db.scalars(stmt.order_by(Post.created_at.desc(), Post.id.desc()).limit(limit + 1)).unique()
    )
    page, next_cursor = split_page(rows, limit, key=lambda post: (post.created_at, post.id))
    return PostPage(items=to_summaries(db, page, viewer), next_cursor=next_cursor)


def posts_in_order(
    db: Session, ids: list[int], viewer: User | None, hidden_authors: set[int]
) -> list[Post]:
    """id 순서대로 글을 읽는다. 그 사이 숨김·삭제됐거나 차단 관계인 글은 빠진다."""
    if not ids:
        return []
    stmt = public_posts(viewer, hidden_authors).where(Post.id.in_(ids))
    found = {post.id: post for post in db.scalars(stmt).unique()}
    return [found[i] for i in ids if i in found]


def ranked_page(
    db: Session, ids: list[int], viewer: User | None, hidden_authors: set[int], limit: int
) -> PostPage:
    """이미 순서가 정해진 id 목록의 한 쪽. 남은 순서는 커서에 담는다."""
    posts = posts_in_order(db, ids[:limit], viewer, hidden_authors)
    return PostPage(items=to_summaries(db, posts, viewer), next_cursor=encode_ids(ids[limit:]))


# ---- 작성·조회·수정·삭제 ----


def create_post(db: Session, author: User, payload: PostCreate) -> Post:
    post = Post(
        author_id=author.id,
        title=payload.title,
        content=payload.content,
        background_color=payload.background_color,
    )
    db.add(post)
    db.flush()
    tags = add_post_tags(db, post.id, collect_tags(payload.content, payload.tags))
    # 사진 연결도 같은 트랜잭션: 글 저장이 실패하면 사진은 uploaded로 남아 다시 붙일 수 있다.
    media_service.attach(db, author, post.id, payload.media_ids)
    record_post(db, "post.created", post, tags)
    notify_mentions(
        db,
        actor_id=author.id,
        text=post.content,
        post_id=post.id,
        post_author_id=author.id,
        source=f"post:{post.id}",
    )
    db.commit()
    db.refresh(post)
    return post


def get_post(db: Session, post_id: int, viewer: User | None) -> Post:
    return visible_post(db, post_id, viewer)


def update_post(db: Session, post_id: int, user: User, payload: PostUpdate) -> Post:
    post = _owned_post(db, post_id, user)
    if post.status == "hidden":
        raise invalid_state("숨김 처리된 글은 수정할 수 없습니다.")

    if "title" in payload:
        post.title = payload["title"]
    previous = post.content
    if "content" in payload:
        post.content = payload["content"]
    if "background_color" in payload:
        post.background_color = payload["background_color"]
    tags = None
    if "content" in payload or "tags" in payload:
        # 수정 화면은 태그 입력값을 함께 보낸다. 보내지 않으면 본문의 #태그만으로 다시 계산한다.
        tags = replace_post_tags(db, post.id, collect_tags(post.content, payload.get("tags", [])))
    post.version += 1
    record_post(db, "post.updated", post, tags)
    notify_mentions(
        db,
        actor_id=user.id,
        text=post.content,
        previous=previous,
        post_id=post.id,
        post_author_id=user.id,
        source=f"post:{post.id}",
    )
    db.commit()
    db.refresh(post)
    return post


def delete_post(db: Session, post_id: int, user: User) -> None:
    """물리 삭제 대신 status=deleted. 숨김 글도 작성자는 지울 수 있다."""
    post = _owned_post(db, post_id, user)
    post.status = "deleted"
    post.deleted_at = utcnow()
    media_keys = media_service.detach_for_deleted_post(db, post.id)
    record_post(db, "post.deleted", post)
    db.commit()
    media_storage.remove(media_keys)


def list_latest(db: Session, viewer: User | None, limit: int, cursor: str | None) -> PostPage:
    hidden = blocked_user_ids(db, viewer.id if viewer else None)
    return page_of(db, public_posts(viewer, hidden), viewer, limit, cursor)


# ---- 좋아요 (BE-LIKE-01) ----


def _likeable_post(db: Session, post_id: int, user: User) -> Post:
    post = lock_post(db, post_id, user)
    if not post.takes_reactions:
        raise invalid_state("숨김 처리된 글에는 좋아요를 누를 수 없습니다.")
    return post


def like(db: Session, post_id: int, user: User, impression_id: UUID | None = None) -> None:
    post = _likeable_post(db, post_id, user)
    if db.get(PostLike, (post.id, user.id)) is not None:
        return
    db.add(PostLike(post_id=post.id, user_id=user.id))
    # 카운터는 DB에서 증감해서 동시 요청에도 값이 맞게 한다.
    db.execute(update(Post).where(Post.id == post.id).values(like_count=Post.like_count + 1))
    payload = {"post_id": post.id, "user_id": user.id} | seen(impression_id)
    write_event(db, "like.added", "post", post.id, payload)
    notify(
        db,
        recipient_id=post.author_id,
        actor_id=user.id,
        type_="like",
        target_type="post",
        target_id=post.id,
        group_key=f"like:post:{post.id}",
    )
    db.commit()


def unlike(db: Session, post_id: int, user: User) -> None:
    post = lock_post(db, post_id, user)
    result = db.execute(
        delete(PostLike).where(PostLike.post_id == post.id, PostLike.user_id == user.id)
    )
    if result.rowcount:
        db.execute(update(Post).where(Post.id == post.id).values(like_count=Post.like_count - 1))
        write_event(db, "like.removed", "post", post.id, {"post_id": post.id, "user_id": user.id})
    db.commit()


# ---- 태그별 글 (BE-TAG-02) ----


def posts_by_tag(
    db: Session, name: str, viewer: User | None, limit: int, cursor: str | None
) -> PostPage:
    normalized = normalize_tag(name)
    if normalized is None:
        return PostPage(items=[], next_cursor=None)
    hidden = blocked_user_ids(db, viewer.id if viewer else None)
    stmt = (
        public_posts(viewer, hidden)
        .join(PostHashtag, PostHashtag.post_id == Post.id)
        .join(Hashtag, Hashtag.id == PostHashtag.hashtag_id)
        .where(Hashtag.name == normalized)
    )
    return page_of(db, stmt, viewer, limit, cursor)


def posts_by_author(
    db: Session, author: User, viewer: User | None, limit: int, cursor: str | None
) -> PostPage:
    """작성 글 목록(BE-SOC-08). 본인이면 숨김 글도, 내가 차단한 사람이면 빈 목록."""
    if viewer is not None and viewer.id == author.id:
        stmt = select(Post).where(
            Post.author_id == author.id, Post.status.in_(("active", "hidden"))
        )
        return page_of(db, stmt, viewer, limit, cursor)
    if author.id in blocked_user_ids(db, viewer.id if viewer else None):
        return PostPage(items=[], next_cursor=None)
    stmt = select(Post).where(Post.author_id == author.id, Post.status == "active")
    return page_of(db, stmt, viewer, limit, cursor)


def reposts_by_user(
    db: Session, user: User, viewer: User | None, limit: int, cursor: str | None
) -> PostPage:
    """프로필의 리포스트 탭. 최근에 리포스트한 순서이고 누구나 본다. 정지된 동안은 본인만 본다."""
    mine = viewer is not None and viewer.id == user.id
    hidden = blocked_user_ids(db, viewer.id if viewer else None)
    if user.id in hidden or (user.is_suspended(utcnow()) and not mine):
        return PostPage(items=[], next_cursor=None)
    stmt = (
        select(Post, Repost.created_at)
        .join(Repost, Repost.post_id == Post.id)
        .where(Repost.user_id == user.id, Post.status == "active", Post.author_id.not_in(hidden))
    )
    condition = older_than(Repost.created_at, Repost.post_id, cursor)
    if condition is not None:
        stmt = stmt.where(condition)
    rows = list(
        db.execute(
            stmt.order_by(Repost.created_at.desc(), Repost.post_id.desc()).limit(limit + 1)
        ).unique()
    )
    page, next_cursor = split_page(rows, limit, key=lambda row: (row[1], row[0].id))
    posts = [row[0] for row in page]
    return PostPage(items=to_summaries(db, posts, viewer), next_cursor=next_cursor)


def count_newer(db: Session, viewer: User | None, since_id: int, author_ids=None) -> int:
    """since_id보다 새 공개 글 수(최대 99). author_ids가 있으면 그 작성자 글만 센다."""
    hidden = blocked_user_ids(db, viewer.id if viewer else None)
    stmt = public_posts(viewer, hidden).where(Post.id > since_id)
    if author_ids is not None:
        stmt = stmt.where(Post.author_id.in_(author_ids))
    limited = stmt.with_only_columns(Post.id).limit(NEW_COUNT_MAX).subquery()
    return db.scalar(select(func.count()).select_from(limited)) or 0
