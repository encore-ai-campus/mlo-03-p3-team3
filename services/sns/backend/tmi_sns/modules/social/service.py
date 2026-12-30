from sqlalchemy import delete, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from tmi_sns.common.outbox import write_event
from tmi_sns.common.schemas import UserSummary
from tmi_sns.core.config import settings
from tmi_sns.core.errors import AppError, auth_required, forbidden, not_found
from tmi_sns.core.pagination import older_than, split_page
from tmi_sns.modules.accounts import business
from tmi_sns.modules.accounts.models import Profile, User
from tmi_sns.modules.media import service as media_service
from tmi_sns.modules.media import storage as media_storage
from tmi_sns.modules.posts.models import MediaAsset, Post
from tmi_sns.modules.social.models import Block, Follow
from tmi_sns.modules.social.schemas import ProfileResponse, ProfileUpdate, UserPage


def user_not_found() -> AppError:
    return not_found("사용자를 찾을 수 없습니다.")


def summary(user: User) -> UserSummary:
    return UserSummary(
        handle=user.handle,
        nickname=user.profile.nickname,
        avatar_url=media_service.avatar_url(user.profile),
    )


# ---- 차단 필터 공용 함수 (BE-SOC-07) ----


def blocked_user_ids(db: Session, viewer_id: int | None) -> set[int]:
    """viewer가 차단했거나 viewer를 차단한 회원 ID. 피드·검색·댓글·프로필이 같이 쓴다."""
    if viewer_id is None:
        return set()
    rows = db.execute(
        select(Block.blocker_id, Block.blocked_id).where(
            or_(Block.blocker_id == viewer_id, Block.blocked_id == viewer_id)
        )
    )
    return {blocked if blocker == viewer_id else blocker for blocker, blocked in rows}


def is_blocked_between(db: Session, a: int, b: int) -> bool:
    return (
        db.scalar(
            select(func.count())
            .select_from(Block)
            .where(
                or_(
                    (Block.blocker_id == a) & (Block.blocked_id == b),
                    (Block.blocker_id == b) & (Block.blocked_id == a),
                )
            )
        )
        > 0
    )


def remove_follows_of(db: Session, user_id: int) -> None:
    """탈퇴할 때 그 회원이 들어간 팔로우를 모두 지운다(BE-ACC-06). commit은 호출한 쪽이 한다."""
    db.execute(
        delete(Follow).where(or_(Follow.follower_id == user_id, Follow.followee_id == user_id))
    )


# ---- 조회 대상 ----


def _active_user(db: Session, handle: str) -> User:
    user = db.scalar(select(User).where(User.handle == handle))
    if user is None or user.status == "withdrawn":
        raise user_not_found()
    return user


def visible_user(db: Session, handle: str, viewer: User | None) -> User:
    """탈퇴했거나 상대가 나를 차단했으면 404. 내가 차단한 상대는 보인다(API 사용자 §1)."""
    user = _active_user(db, handle)
    if viewer is not None and _has_block(db, blocker_id=user.id, blocked_id=viewer.id):
        raise user_not_found()
    return user


def _has_block(db: Session, blocker_id: int, blocked_id: int) -> bool:
    return db.get(Block, (blocker_id, blocked_id)) is not None


# ---- 프로필 (BE-SOC-01·02) ----


def profile(db: Session, handle: str, viewer: User | None) -> ProfileResponse:
    user = visible_user(db, handle, viewer)

    def count(stmt) -> int:
        return db.scalar(stmt) or 0

    return ProfileResponse(
        handle=user.handle,
        nickname=user.profile.nickname,
        bio=user.profile.bio,
        avatar_url=media_service.avatar_url(user.profile),
        avatar_detail_url=media_service.avatar_detail_url(user.profile),
        post_count=count(
            select(func.count()).where(Post.author_id == user.id, Post.status == "active")
        ),
        follower_count=count(select(func.count()).where(Follow.followee_id == user.id)),
        following_count=count(select(func.count()).where(Follow.follower_id == user.id)),
        followed_by_me=viewer is not None and db.get(Follow, (viewer.id, user.id)) is not None,
        blocked_by_me=viewer is not None and _has_block(db, viewer.id, user.id),
        business=business.public_view(db, user, viewer),
        created_at=user.created_at,
    )


def update_profile(db: Session, user: User, payload: ProfileUpdate) -> None:
    track = settings.account_nickname_outbox_enabled and "nickname" in payload
    if track:
        # 탈퇴도 users 행을 먼저 변경한다. 같은 회원의 Outbox 번호가 커밋 순서를 따르게 한다.
        status = db.scalar(select(User.status).where(User.id == user.id).with_for_update())
        if status in (None, "withdrawn"):
            raise auth_required()
    profile = db.get(Profile, user.id, with_for_update=True, populate_existing=True)
    old_key = None
    if "avatar_media_id" in payload:
        old_key = replace_avatar(db, profile, payload["avatar_media_id"])
    if "nickname" in payload and payload["nickname"] != profile.nickname:
        profile.nickname = payload["nickname"]
        if track:
            write_event(db, "account.nickname_changed", "user", user.id, {"user_id": user.id})
    if "bio" in payload:
        profile.bio = payload["bio"]
    db.commit()
    if old_key:
        media_storage.remove([old_key, media_storage.thumb_key(old_key)])


def replace_avatar(db: Session, profile: Profile, media_id: int | None) -> str | None:
    if profile.avatar_media_id == media_id:
        return None
    if media_id is not None:
        asset = db.get(MediaAsset, media_id, with_for_update=True, populate_existing=True)
        if (
            asset is None
            or asset.owner_id != profile.user_id
            or asset.kind != "image"
            or asset.status != "uploaded"
            or asset.post_id is not None
        ):
            raise AppError(422, "VALIDATION_ERROR", "프로필에 사용할 수 없는 사진이에요.")
        asset.status = "attached"
    previous = profile.avatar_media
    profile.avatar_media_id = media_id
    if (
        previous is not None
        and previous.owner_id == profile.user_id
        and previous.status == "attached"
        and previous.post_id is None
        and not media_storage.referenced(db, previous.id)
    ):
        previous.status = "deleted"
        return previous.storage_key
    return None


# ---- 팔로우 (BE-SOC-03·04) ----


def follow(db: Session, user: User, handle: str) -> None:
    target = visible_user(db, handle, user)
    if target.id == user.id:
        raise AppError(422, "SELF_FOLLOW", "자기 자신은 팔로우할 수 없습니다.")
    if is_blocked_between(db, user.id, target.id):
        raise forbidden("차단 관계에서는 팔로우할 수 없습니다.")
    if db.get(Follow, (user.id, target.id)) is not None:
        return

    db.add(Follow(follower_id=user.id, followee_id=target.id))
    write_event(
        db, "follow.created", "user", target.id, {"follower_id": user.id, "followee_id": target.id}
    )
    # notifications가 이 모듈의 차단 함수를 쓰므로 여기서는 함수 안에서 가져온다.
    from tmi_sns.modules.notifications.service import notify

    notify(
        db,
        recipient_id=target.id,
        actor_id=user.id,
        type_="follow",
        target_type="user",
        target_id=user.id,
        group_key=f"follow:user:{user.id}",
    )
    try:
        db.commit()
    except IntegrityError:
        # 같은 요청이 동시에 와서 이미 팔로우된 경우. 결과가 같으므로 성공으로 본다.
        db.rollback()


def unfollow(db: Session, user: User, handle: str) -> None:
    target = _active_user(db, handle)
    result = db.execute(
        delete(Follow).where(Follow.follower_id == user.id, Follow.followee_id == target.id)
    )
    if result.rowcount:
        write_event(
            db,
            "follow.removed",
            "user",
            target.id,
            {"follower_id": user.id, "followee_id": target.id},
        )
    db.commit()


def _user_page(db: Session, stmt, user_col, created_col, viewer: User | None, limit, cursor):
    hidden = blocked_user_ids(db, viewer.id if viewer else None)
    stmt = stmt.where(User.status != "withdrawn")
    if hidden:
        stmt = stmt.where(user_col.notin_(hidden))
    condition = older_than(created_col, user_col, cursor)
    if condition is not None:
        stmt = stmt.where(condition)
    rows = list(
        db.execute(stmt.order_by(created_col.desc(), user_col.desc()).limit(limit + 1)).all()
    )
    page, next_cursor = split_page(rows, limit, key=lambda row: (row[1], row[0].id))
    return UserPage(items=[summary(row[0]) for row in page], next_cursor=next_cursor)


def followers(db: Session, handle: str, viewer: User | None, limit: int, cursor: str | None):
    target = visible_user(db, handle, viewer)
    stmt = (
        select(User, Follow.created_at)
        .join(Follow, Follow.follower_id == User.id)
        .where(Follow.followee_id == target.id)
    )
    return _user_page(db, stmt, Follow.follower_id, Follow.created_at, viewer, limit, cursor)


def following(db: Session, handle: str, viewer: User | None, limit: int, cursor: str | None):
    target = visible_user(db, handle, viewer)
    stmt = (
        select(User, Follow.created_at)
        .join(Follow, Follow.followee_id == User.id)
        .where(Follow.follower_id == target.id)
    )
    return _user_page(db, stmt, Follow.followee_id, Follow.created_at, viewer, limit, cursor)


# ---- 차단 (BE-SOC-05·06) ----


def block(db: Session, user: User, handle: str) -> None:
    """차단하면 같은 트랜잭션에서 양방향 팔로우를 지운다."""
    target = _active_user(db, handle)
    if target.id == user.id:
        raise AppError(422, "SELF_BLOCK", "자기 자신은 차단할 수 없습니다.")
    if _has_block(db, user.id, target.id):
        return

    db.add(Block(blocker_id=user.id, blocked_id=target.id))
    db.execute(
        delete(Follow).where(
            or_(
                (Follow.follower_id == user.id) & (Follow.followee_id == target.id),
                (Follow.follower_id == target.id) & (Follow.followee_id == user.id),
            )
        )
    )
    write_event(
        db, "block.created", "user", target.id, {"blocker_id": user.id, "blocked_id": target.id}
    )
    try:
        db.commit()
    except IntegrityError:
        db.rollback()


def unblock(db: Session, user: User, handle: str) -> None:
    target = _active_user(db, handle)
    result = db.execute(
        delete(Block).where(Block.blocker_id == user.id, Block.blocked_id == target.id)
    )
    if result.rowcount:
        write_event(
            db,
            "block.removed",
            "user",
            target.id,
            {"blocker_id": user.id, "blocked_id": target.id},
        )
    db.commit()


def my_blocks(db: Session, user: User, limit: int, cursor: str | None) -> UserPage:
    stmt = (
        select(User, Block.created_at)
        .join(Block, Block.blocked_id == User.id)
        .where(Block.blocker_id == user.id, User.status != "withdrawn")
    )
    condition = older_than(Block.created_at, Block.blocked_id, cursor)
    if condition is not None:
        stmt = stmt.where(condition)
    rows = list(
        db.execute(
            stmt.order_by(Block.created_at.desc(), Block.blocked_id.desc()).limit(limit + 1)
        ).all()
    )
    page, next_cursor = split_page(rows, limit, key=lambda row: (row[1], row[0].id))
    return UserPage(items=[summary(row[0]) for row in page], next_cursor=next_cursor)
