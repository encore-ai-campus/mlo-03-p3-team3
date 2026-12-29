"""광고 이미지 올리기. 검사·변환과 저장 방식은 SNS 업로드(BE-MED-01)와 같다."""

import threading

from pydantic import BaseModel
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from tmi_advertiser.core.errors import AppError
from tmi_advertiser.modules.accounts.models import User
from tmi_advertiser.modules.media import images, storage
from tmi_advertiser.modules.posts.models import MediaAsset

# 변환은 CPU·메모리를 쓰므로 프로세스당 동시에 2장까지만 처리한다.
_CONVERT_SLOTS = threading.BoundedSemaphore(2)
_CONVERT_WAIT_SECONDS = 10


class MediaUploaded(BaseModel):
    media_id: int
    url: str
    thumb_url: str
    width: int
    height: int


def upload(db: Session, owner: User, data: bytes, square: bool = False) -> MediaUploaded:
    base = storage.root()
    if not _CONVERT_SLOTS.acquire(timeout=_CONVERT_WAIT_SECONDS):
        raise AppError(503, "MEDIA_BUSY", "사진을 처리하는 중이에요. 잠시 후 다시 시도해 주세요.")
    try:
        processed = images.process(data, square)
    finally:
        _CONVERT_SLOTS.release()
    key = storage.new_post_key(owner.id)
    thumb = storage.thumb_key(key)
    written: list[str] = []
    try:
        for name, variant in ((key, processed.detail), (thumb, processed.thumb)):
            storage.write(base, name, variant.data)
            written.append(name)
        asset = MediaAsset(
            owner_id=owner.id,
            kind="image",
            storage_key=key,
            mime_type="image/webp",
            byte_size=len(processed.detail.data),
            width=processed.detail.width,
            height=processed.detail.height,
            status="uploaded",
        )
        db.add(asset)
        db.commit()
    except Exception as error:
        db.rollback()
        storage.remove(written)
        if not isinstance(error, (OSError, SQLAlchemyError)):
            raise
        raise storage.storage_unavailable() from None
    return MediaUploaded(
        media_id=asset.id,
        url=storage.url_for(key),
        thumb_url=storage.url_for(thumb),
        width=asset.width,
        height=asset.height,
    )
