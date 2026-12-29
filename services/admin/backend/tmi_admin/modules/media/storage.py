"""사진 파일 저장소 (local 또는 s3).

DB에는 저장소에 독립적인 키(상대 경로)만 둔다. 목록용 사진은 상세 키에서
이름만 바꾼 키(`<이름>_t480.webp`)에 두므로 DB 컬럼을 늘리지 않는다.
"""

import logging
import os
import time
from pathlib import Path, PurePosixPath
from threading import Lock

from sqlalchemy import select

from tmi_admin.core import s3
from tmi_admin.core.config import settings
from tmi_admin.modules.accounts.models import Profile
from tmi_admin.modules.ads.models import AdCreative

logger = logging.getLogger("app.media")

THUMB_SUFFIX = "_t480"


def thumb_key(key: str) -> str:
    path = PurePosixPath(key)
    return str(path.with_name(f"{path.stem}{THUMB_SUFFIX}{path.suffix}"))


# 피드는 글과 프로필마다 작은 이미지가 있는지 묻는다. NFS 확인이 쌓이면 응답이 느려지므로
# 결과를 프로세스 메모리에 둔다(#180).
# 작은 이미지는 DB 행보다 먼저 만들고 덮어쓰지 않아 잘 바뀌지 않는다.
PREVIEW_FOUND_TTL = 3600
PREVIEW_MISSING_TTL = 600
PREVIEW_CACHE_SIZE = 50_000
_previews: dict[tuple[str, str], tuple[bool, float]] = {}
# 게시물 사진은 월별 폴더에 모여 있다. 폴더 목록을 한 번 읽으면 처음 보는 글도 따로 확인하지 않는다.
_listings: dict[tuple[str, str], tuple[frozenset[str], float]] = {}
_listing_lock = Lock()


def _listed_previews(folder: str) -> frozenset[str]:
    cache_key = (str(settings.media_root), folder)
    with _listing_lock:
        cached = _listings.get(cache_key)
        if cached is not None and time.monotonic() < cached[1]:
            return cached[0]
        try:
            with os.scandir(_path(Path(settings.media_root), folder)) as entries:
                names = frozenset(e.name for e in entries if THUMB_SUFFIX in e.name)
        except OSError:
            names = frozenset()
        _listings[cache_key] = (names, time.monotonic() + PREVIEW_FOUND_TTL)
        return names


def _preview_exists(candidate: str) -> bool:
    cache_key = (str(settings.media_root), candidate)
    now = time.monotonic()
    cached = _previews.get(cache_key)
    if cached is not None and now < cached[1]:
        return cached[0]
    path = PurePosixPath(candidate)
    # 프로필 사진은 회원마다 폴더가 달라 목록을 읽는 이득이 없다.
    grouped = candidate.startswith(settings.post_media_path.split("{", 1)[0])
    # 목록을 읽은 뒤에 올라온 사진은 목록에 없으므로 파일을 직접 확인한다.
    exists = (grouped and path.name in _listed_previews(str(path.parent))) or _path(
        Path(settings.media_root), candidate
    ).is_file()
    if len(_previews) >= PREVIEW_CACHE_SIZE:
        _previews.clear()
    _previews[cache_key] = (exists, now + (PREVIEW_FOUND_TTL if exists else PREVIEW_MISSING_TTL))
    return exists


def image_preview_key(key: str) -> str:
    if settings.storage_backend == "s3":
        return thumb_key(key)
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


def _forget_preview(key: str) -> None:
    """목록에는 남아 있을 수 있으므로 없다고 적어 둔다. 목록이 만료될 때까지 유지한다."""
    if THUMB_SUFFIX in key:
        expires = time.monotonic() + PREVIEW_FOUND_TTL
        _previews[(str(settings.media_root), key)] = (False, expires)


def remove(keys: list[str], *, base: Path | None = None) -> None:
    """실패한 삭제는 운영자가 참조를 재확인할 수 있도록 키를 기록한다."""
    if settings.storage_backend == "s3":
        for key in keys:
            if not s3.allowed(key):
                logger.warning("허용하지 않은 미디어 삭제 키")
                continue
            try:
                settings.s3.delete(key)
            except s3.ERRORS as error:
                logger.warning("미디어 삭제 재시도 key=%r error=%s", key, type(error).__name__)
        return
    if base is None:
        if not settings.media_root:
            for key in keys:
                logger.warning("미디어 삭제 재시도 key=%r", key)
            return
        base = Path(settings.media_root)
    for key in keys:
        _forget_preview(key)
        try:
            _path(base, key).unlink(missing_ok=True)
        except (OSError, ValueError):
            logger.warning("미디어 삭제 재시도 key=%r", key)


def referenced(db, media_id: int, *, excluding_ad: int | None = None) -> bool:
    """첨부를 바꾸는 트랜잭션 안에서 다른 프로필·광고 참조를 확인한다."""
    ads = select(AdCreative.id).where(AdCreative.media_id == media_id)
    if excluding_ad is not None:
        ads = ads.where(AdCreative.id != excluding_ad)
    avatars = select(Profile.user_id).where(Profile.avatar_media_id == media_id)
    return any(db.scalar(stmt.limit(1).with_for_update()) is not None for stmt in (ads, avatars))
