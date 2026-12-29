"""대화방에서만 열람할 수 있는 첨부 파일."""

from pathlib import Path
from typing import BinaryIO
from uuid import uuid4

from tmi_sns.core.config import settings
from tmi_sns.core.errors import AppError, not_found
from tmi_sns.modules.media import images, storage
from tmi_sns.modules.media.service import prepare_image
from tmi_sns.modules.posts.models import MediaAsset

MEDIA_TYPES = ("image", "video")
MAX_VIDEO_BYTES = 20 * 1024 * 1024
PRIVATE_PREFIX = "chat/"
MP4_BRANDS = {b"isom", b"iso2", b"iso4", b"iso5", b"iso6", b"mp41", b"mp42", b"avc1", b"M4V "}


def unavailable() -> AppError:
    return AppError(503, "STORAGE_UNAVAILABLE", "채팅 첨부 저장소를 이용할 수 없어요.")


def media_root() -> Path | None:
    if settings.storage_backend == "s3":
        return None
    if not settings.chat_media_root:
        raise unavailable()
    root = Path(settings.chat_media_root).resolve()
    if not root.is_dir():
        raise unavailable()
    if settings.media_root:
        public = Path(settings.media_root).resolve()
        if root.is_relative_to(public) or public.is_relative_to(root):
            raise unavailable()
    return root


def _is_mp4(data: bytes) -> bool:
    # 파일 형식, 메타데이터와 미디어 데이터 상자를 확인한다.
    if len(data) < 16 or data[4:8] != b"ftyp" or data[8:12] not in MP4_BRANDS:
        return False
    offset = 0
    box_types = set()
    while offset + 8 <= len(data):
        size = int.from_bytes(data[offset : offset + 4])
        box = data[offset + 4 : offset + 8]
        header_size = 8
        if size == 1:
            header_size = 16
            size = int.from_bytes(data[offset + 8 : offset + header_size])
        elif size == 0:
            size = len(data) - offset
        if size < header_size or offset + size > len(data):
            return False
        if size > header_size:
            box_types.add(box)
        offset += size
    return offset == len(data) and {b"ftyp", b"moov", b"mdat"} <= box_types


def store(file: BinaryIO, owner_id: int) -> tuple[MediaAsset, Path | None]:
    base = media_root()
    data = file.read(MAX_VIDEO_BYTES + 1)
    if len(data) > MAX_VIDEO_BYTES:
        raise AppError(413, "FILE_TOO_LARGE", "동영상은 20MB 이하만 보낼 수 있어요.")
    if images.sniff(data[:12]):
        photo = prepare_image(data).detail
        data, width, height = photo.data, photo.width, photo.height
        kind, mime, extension = "image", "image/webp", "webp"
    elif _is_mp4(data):
        width, height = 0, 0
        kind, mime, extension = "video", "video/mp4", "mp4"
    else:
        raise AppError(
            422, "UNSUPPORTED_MEDIA", "JPEG, PNG, WebP 사진과 MP4 동영상을 보낼 수 있어요."
        )

    key = f"{PRIVATE_PREFIX}{uuid4().hex}.{extension}"
    try:
        storage.write(base, key, data)
    except OSError as error:
        raise unavailable() from error
    asset = MediaAsset(
        owner_id=owner_id,
        storage_key=key,
        kind=kind,
        mime_type=mime,
        byte_size=len(data),
        width=width,
        height=height,
        status="attached",
    )
    return asset, base


def file_path(asset: MediaAsset) -> Path:
    base = media_root()
    if base is None:
        raise unavailable()
    path = (base / asset.storage_key).resolve()
    if not path.is_relative_to(base) or not path.is_file():
        raise not_found("첨부 파일을 찾을 수 없어요.")
    return path
