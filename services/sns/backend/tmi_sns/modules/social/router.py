from fastapi import APIRouter, Response, status

from tmi_sns.common.deps import ActiveUser, CurrentUser, Db, OptionalUser
from tmi_sns.core.errors import AppError
from tmi_sns.core.pagination import DEFAULT_LIMIT, Limit
from tmi_sns.modules.posts import service as posts_service
from tmi_sns.modules.posts.schemas import PostPage
from tmi_sns.modules.social import service
from tmi_sns.modules.social.schemas import ProfileResponse, ProfileUpdate, UserPage

router = APIRouter(prefix="/api", tags=["social"])

NO_CONTENT = {"status_code": status.HTTP_204_NO_CONTENT, "response_class": Response}


@router.get("/users/{handle}", response_model=ProfileResponse)
def read_profile(handle: str, viewer: OptionalUser, db: Db) -> ProfileResponse:
    return service.profile(db, handle, viewer)


@router.patch("/me/profile", response_model=ProfileResponse)
def edit_profile(payload: ProfileUpdate, user: ActiveUser, db: Db) -> ProfileResponse:
    if not payload:
        raise AppError(422, "VALIDATION_ERROR", "수정할 프로필 정보를 입력해 주세요.")
    service.update_profile(db, user, payload)
    return service.profile(db, user.handle, user)


@router.put("/users/{handle}/follow", **NO_CONTENT)
def follow(handle: str, user: ActiveUser, db: Db) -> None:
    service.follow(db, user, handle)


@router.delete("/users/{handle}/follow", **NO_CONTENT)
def unfollow(handle: str, user: CurrentUser, db: Db) -> None:
    # 관계를 끊는 쪽은 정지 회원에게도 허용한다.
    service.unfollow(db, user, handle)


@router.get("/users/{handle}/posts", response_model=PostPage)
def list_user_posts(
    handle: str,
    viewer: OptionalUser,
    db: Db,
    limit: Limit = DEFAULT_LIMIT,
    cursor: str | None = None,
) -> PostPage:
    author = service.visible_user(db, handle, viewer)
    return posts_service.posts_by_author(db, author, viewer, limit, cursor)


@router.get("/users/{handle}/reposts", response_model=PostPage)
def list_user_reposts(
    handle: str,
    viewer: OptionalUser,
    db: Db,
    limit: Limit = DEFAULT_LIMIT,
    cursor: str | None = None,
) -> PostPage:
    user = service.visible_user(db, handle, viewer)
    return posts_service.reposts_by_user(db, user, viewer, limit, cursor)


@router.get("/users/{handle}/followers", response_model=UserPage)
def list_followers(
    handle: str,
    viewer: OptionalUser,
    db: Db,
    limit: Limit = DEFAULT_LIMIT,
    cursor: str | None = None,
) -> UserPage:
    return service.followers(db, handle, viewer, limit, cursor)


@router.get("/users/{handle}/following", response_model=UserPage)
def list_following(
    handle: str,
    viewer: OptionalUser,
    db: Db,
    limit: Limit = DEFAULT_LIMIT,
    cursor: str | None = None,
) -> UserPage:
    return service.following(db, handle, viewer, limit, cursor)


# 차단·해제는 자기 보호 수단이라 정지 회원에게도 허용한다.
@router.put("/users/{handle}/block", **NO_CONTENT)
def block(handle: str, user: CurrentUser, db: Db) -> None:
    service.block(db, user, handle)


@router.delete("/users/{handle}/block", **NO_CONTENT)
def unblock(handle: str, user: CurrentUser, db: Db) -> None:
    service.unblock(db, user, handle)


@router.get("/me/blocks", response_model=UserPage)
def list_my_blocks(
    user: CurrentUser, db: Db, limit: Limit = DEFAULT_LIMIT, cursor: str | None = None
) -> UserPage:
    return service.my_blocks(db, user, limit, cursor)
