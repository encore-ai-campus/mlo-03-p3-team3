from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.modules.posts.schemas import PostCreate, PostCreated
from app.modules.posts.service import create_post

router = APIRouter(prefix="/api/posts", tags=["posts"])


@router.post("", response_model=PostCreated, status_code=status.HTTP_201_CREATED)
def write_post(payload: PostCreate, db: Annotated[Session | None, Depends(get_db)]) -> PostCreated:
    if db is None:
        raise HTTPException(status_code=503, detail="게시글 저장을 사용할 수 없습니다.")

    try:
        return create_post(db, payload)
    except SQLAlchemyError as error:
        raise HTTPException(status_code=503, detail="게시글을 저장하지 못했습니다.") from error
