from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.config import POST_DELETE_TEST_ENABLED, POST_UPDATE_TEST_ENABLED
from app.db.session import get_db
from app.modules.posts.schemas import PostCreate, PostCreated, PostResponse, PostUpdate
from app.modules.posts.service import create_post, delete_post, update_post

router = APIRouter(prefix="/api/posts1", tags=["posts"])


@router.post("", response_model=PostCreated, status_code=status.HTTP_201_CREATED)
def write_post(payload: PostCreate, db: Annotated[Session | None, Depends(get_db)]) -> PostCreated:
    if db is None:
        raise HTTPException(status_code=503, detail="게시글 저장을 사용할 수 없습니다.")

    try:
        return create_post(db, payload)
    except SQLAlchemyError as error:
        raise HTTPException(status_code=503, detail="게시글을 저장하지 못했습니다.") from error


@router.patch("/{post_id}", response_model=PostResponse)
def edit_post(
    post_id: int,
    payload: PostUpdate,
    db: Annotated[Session | None, Depends(get_db)],
) -> PostResponse:
    if not POST_UPDATE_TEST_ENABLED:
        raise HTTPException(status_code=404, detail="게시글 수정 테스트가 비활성화되어 있습니다.")
    if not payload:
        raise HTTPException(status_code=422, detail="수정할 제목이나 본문을 입력해 주세요.")
    if db is None:
        raise HTTPException(status_code=503, detail="게시글 수정을 사용할 수 없습니다.")

    try:
        post = update_post(db, post_id, payload)
    except SQLAlchemyError as error:
        raise HTTPException(status_code=503, detail="게시글을 수정하지 못했습니다.") from error

    if post is None:
        raise HTTPException(status_code=404, detail="게시글을 찾을 수 없습니다.")
    return post


@router.delete("/{post_id}", status_code=status.HTTP_204_NO_CONTENT, response_class=Response)
def remove_post(post_id: int, db: Annotated[Session | None, Depends(get_db)]) -> None:
    if not POST_DELETE_TEST_ENABLED:
        raise HTTPException(status_code=404, detail="게시글 삭제 테스트가 비활성화되어 있습니다.")
    if db is None:
        raise HTTPException(status_code=503, detail="게시글 삭제를 사용할 수 없습니다.")

    try:
        deleted = delete_post(db, post_id)
    except SQLAlchemyError as error:
        raise HTTPException(status_code=503, detail="게시글을 삭제하지 못했습니다.") from error

    if not deleted:
        raise HTTPException(status_code=404, detail="게시글을 찾을 수 없습니다.")
