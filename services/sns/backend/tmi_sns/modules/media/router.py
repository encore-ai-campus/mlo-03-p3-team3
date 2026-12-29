from typing import Literal

from fastapi import APIRouter, Response, UploadFile, status

from tmi_sns.common.deps import ActiveUser, Db
from tmi_sns.common.ratelimit import limiter
from tmi_sns.modules.media import images, service
from tmi_sns.modules.media.schemas import MediaUploaded

router = APIRouter(prefix="/api/media", tags=["media"])

# 업로드: 회원별 1분 20장(handoff 제안값)
UPLOAD_LIMIT = 20
UPLOAD_WINDOW = 60


@router.post("", response_model=MediaUploaded, status_code=status.HTTP_201_CREATED)
def upload_media(
    file: UploadFile, user: ActiveUser, db: Db, purpose: Literal["post", "profile"] = "post"
) -> MediaUploaded:
    limiter.consume(f"media-upload:{user.id}", UPLOAD_LIMIT, UPLOAD_WINDOW)
    # 한도보다 1바이트만 더 읽어 크기 초과를 판단한다(큰 파일을 통째로 메모리에 올리지 않음).
    data = file.file.read(images.MAX_BYTES + 1)
    return service.upload(db, user, data, for_profile=purpose == "profile")


@router.delete("/{media_id}", status_code=status.HTTP_204_NO_CONTENT, response_class=Response)
def delete_media(media_id: int, user: ActiveUser, db: Db) -> Response:
    service.delete(db, user, media_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
