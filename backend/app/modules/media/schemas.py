from typing import Literal

from pydantic import BaseModel

MediaKind = Literal["image", "video"]


class MediaUploaded(BaseModel):
    """API 사용자 §2 POST /api/media 응답. thumb_url은 목록용 작은 사진(필드 추가)."""

    id: int
    url: str
    thumb_url: str
    width: int
    height: int
    status: str


class MediaItem(BaseModel):
    """PostDetail.media 항목. 작은 이미지가 없으면 thumb_url은 원본 URL을 쓴다."""

    id: int
    kind: MediaKind
    url: str
    thumb_url: str
    width: int
    height: int
