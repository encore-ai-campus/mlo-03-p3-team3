from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.modules.posts.schemas import PostCreate, PostCreated, PostResponse
from app.modules.posts.service import create_post, list_posts

router = APIRouter(prefix="/api/posts", tags=["posts"])


@router.get("", response_model=list[PostResponse])
def read_posts(db: Annotated[Session | None, Depends(get_db)]) -> list[PostResponse]:
    if db is None:
        raise HTTPException(status_code=503, detail="게시글 조회를 사용할 수 없습니다.")

    try:
        return list_posts(db)
    except SQLAlchemyError as error:
        raise HTTPException(status_code=503, detail="게시글을 조회하지 못했습니다.") from error


@router.post("", response_model=PostCreated, status_code=status.HTTP_201_CREATED)
def write_post(payload: PostCreate, db: Annotated[Session | None, Depends(get_db)]) -> PostCreated:
    if db is None:
        raise HTTPException(status_code=503, detail="게시글 저장을 사용할 수 없습니다.")

    try:
        return create_post(db, payload)
    except SQLAlchemyError as error:
        raise HTTPException(status_code=503, detail="게시글을 저장하지 못했습니다.") from error
