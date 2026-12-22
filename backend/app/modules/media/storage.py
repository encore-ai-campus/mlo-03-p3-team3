"""사진 파일 저장소 (STORAGE_BACKEND=local).

MEDIA_ROOT 아래에 저장하고 DB에는 키(상대 경로)만 둔다. 목록용 사진은 상세 키에서
이름만 바꾼 키(`<이름>_t480.webp`)에 두므로 DB 컬럼을 늘리지 않는다.
"""

import logging
import os
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath

from app.core.config import settings
from app.core.errors import AppError

logger = logging.getLogger("app.media")

THUMB_SUFFIX = "_t480"


def storage_unavailable() -> AppError:
    return AppError(503, "STORAGE_UNAVAILABLE", "사진 저장소가 아직 준비되지 않았어요.")


def root() -> Path:
    """MEDIA_ROOT가 없거나 디렉터리가 아니면 503(마운트가 빠진 서버에서 로컬 디스크에 쓰지 않게)."""
    if not settings.media_root:
        raise storage_unavailable()
    path = Path(settings.media_root)
    if not path.is_dir():
        raise storage_unavailable()
    return path


def new_post_key(owner_id: int, ext: str = "webp") -> str:
    now = datetime.now(UTC)
    # 업로드 시점에는 게시물 번호가 없다. {post_id}를 쓰는 설정이면 'pending' 폴더에 둔다.
    return settings.post_media_path.format(
        year=f"{now.year:04d}",
        month=f"{now.month:02d}",
        uuid=uuid.uuid4().hex,
        ext=ext,
        post_id="pending",
        user_id=owner_id,
    ).lstrip("/")


def new_profile_key(owner_id: int) -> str:
    return settings.profile_media_path.format(
        user_id=owner_id, uuid=uuid.uuid4().hex, ext="webp"
    ).lstrip("/")


def thumb_key(key: str) -> str:
    path = PurePosixPath(key)
    return str(path.with_name(f"{path.stem}{THUMB_SUFFIX}{path.suffix}"))


# 피드는 글과 프로필마다 작은 이미지가 있는지 묻는다. NFS 확인이 쌓여 백엔드 CPU를 쓰므로
# 결과를 프로세스 메모리에 잠시 둔다(#180). 파일 이름은 새로 만들 때마다 달라 덮어쓰지 않는다.
PREVIEW_FOUND_TTL = 3600
PREVIEW_MISSING_TTL = 60
PREVIEW_CACHE_SIZE = 50_000
_previews: dict[tuple[str, str], tuple[bool, float]] = {}


def _preview_exists(candidate: str) -> bool:
    cache_key = (str(settings.media_root), candidate)
    now = time.monotonic()
    cached = _previews.get(cache_key)
    if cached is not None and now < cached[1]:
        return cached[0]
    exists = _path(Path(settings.media_root), candidate).is_file()
    if len(_previews) >= PREVIEW_CACHE_SIZE:
        _previews.clear()
    _previews[cache_key] = (exists, now + (PREVIEW_FOUND_TTL if exists else PREVIEW_MISSING_TTL))
    return exists


def image_preview_key(key: str) -> str:
    if not settings.media_root:
        return key
    candidate = thumb_key(key)
    return candidate if _preview_exists(candidate) else key


def url_for(key: str) -> str:
    return settings.media_url_prefix + key


def _path(base: Path, key: str) -> Path:
    path = (base / key).resolve()
    if not path.is_relative_to(base.resolve()):
        raise ValueError(f"저장 키가 MEDIA_ROOT 밖을 가리킵니다: {key}")
    return path


def write(base: Path, key: str, data: bytes) -> None:
    """임시 파일에 쓰고 fsync한 뒤 이름을 바꿔, 반쯤 쓴 파일이 공개되지 않게 한다."""
    path = _path(base, key)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    try:
        with open(tmp, "wb") as file:
            file.write(data)
            file.flush()
            os.fsync(file.fileno())
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def remove(keys: list[str], *, base: Path | None = None) -> None:
    """파일 삭제는 실패해도 요청을 실패시키지 않는다. 남은 파일은 정리 배치(BE-MED-03)가 지운다."""
    if base is None:
        if not settings.media_root:
            return
        base = Path(settings.media_root)
    for key in keys:
        _previews.pop((str(settings.media_root), key), None)
        try:
            _path(base, key).unlink(missing_ok=True)
        except (OSError, ValueError):
            logger.warning("media file delete failed: %s", key)
