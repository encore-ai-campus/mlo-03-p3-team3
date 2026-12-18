from fastapi import APIRouter, Response, status

from app.common.deps import ActiveUser, Db, OptionalUser
from app.common.ratelimit import limiter
from app.core.errors import AppError
from app.core.pagination import DEFAULT_LIMIT, Limit
from app.modules.posts import service
from app.modules.posts.schemas import PostCreate, PostCreated, PostDetail, PostPage, PostUpdate

router = APIRouter(prefix="/api/posts", tags=["posts"])

# 게시물 작성: 회원별 1분에 5건 (API 공통 규칙 §1.6)
POST_CREATE_LIMIT = 5
POST_CREATE_WINDOW = 60


@router.post("", response_model=PostCreated, status_code=status.HTTP_201_CREATED)
def write_post(payload: PostCreate, user: ActiveUser, db: Db) -> PostCreated:
    limiter.consume(f"post-create:{user.id}", POST_CREATE_LIMIT, POST_CREATE_WINDOW)
    post = service.create_post(db, user, payload)
    return PostCreated(**service.to_detail(post, user).model_dump())


@router.get("", response_model=PostPage)
def list_posts(
    viewer: OptionalUser, db: Db, limit: Limit = DEFAULT_LIMIT, cursor: str | None = None
) -> PostPage:
    return service.list_latest(db, viewer, limit, cursor)


@router.get("/{post_id}", response_model=PostDetail)
def read_post(post_id: int, viewer: OptionalUser, db: Db) -> PostDetail:
    return service.to_detail(service.get_post(db, post_id, viewer), viewer)


@router.patch("/{post_id}", response_model=PostDetail)
def edit_post(post_id: int, payload: PostUpdate, user: ActiveUser, db: Db) -> PostDetail:
    if not payload:
        raise AppError(422, "VALIDATION_ERROR", "수정할 제목이나 본문을 입력해 주세요.")
    return service.to_detail(service.update_post(db, post_id, user, payload), user)


@router.delete("/{post_id}", status_code=status.HTTP_204_NO_CONTENT, response_class=Response)
def remove_post(post_id: int, user: ActiveUser, db: Db) -> None:
    service.delete_post(db, post_id, user)
