"""사진 파일 저장소 (local 또는 s3).

DB에는 저장소에 독립적인 키(상대 경로)만 둔다. 목록용 사진은 상세 키에서
이름만 바꾼 키(`<이름>_t480.webp`)에 두므로 DB 컬럼을 늘리지 않는다.
"""

import logging
import os
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from threading import Lock

from sqlalchemy import select

from tmi_sns.core import s3
from tmi_sns.core.config import settings
from tmi_sns.core.errors import AppError
from tmi_sns.modules.accounts.models import Profile
from tmi_sns.modules.ads.models import AdCreative

logger = logging.getLogger("app.media")

THUMB_SUFFIX = "_t480"


def storage_unavailable() -> AppError:
    return AppError(503, "STORAGE_UNAVAILABLE", "사진 저장소가 아직 준비되지 않았어요.")


def root() -> Path | None:
    """MEDIA_ROOT가 없거나 디렉터리가 아니면 503(마운트가 빠진 서버에서 로컬 디스크에 쓰지 않게)."""
    if settings.storage_backend == "s3":
        return None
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


def clear_preview_cache() -> None:
    _previews.clear()
    _listings.clear()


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


def write(base: Path | None, key: str, data: bytes) -> None:
    """완료한 파일만 새 키로 게시한다. 기존 키는 덮어쓰지 않는다."""
    if settings.storage_backend == "s3":
        if not s3.allowed(key, chat=key.startswith("chat/")) or not key.endswith((".webp", ".mp4")):
            raise OSError("허용되지 않은 미디어 키")
        try:
            settings.s3.put(key, data, "video/mp4" if key.endswith(".mp4") else "image/webp")
        except s3.ERRORS:
            raise OSError("S3 저장 실패") from None
        return
    path = _path(base, key)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    try:
        with open(tmp, "wb") as file:
            file.write(data)
            file.flush()
            os.fsync(file.fileno())
        os.link(tmp, path)  # 기존 키를 덮어쓰지 않는다.
    finally:
        tmp.unlink(missing_ok=True)


def _forget_preview(key: str) -> None:
    """목록에는 남아 있을 수 있으므로 없다고 적어 둔다. 목록이 만료될 때까지 유지한다."""
    if THUMB_SUFFIX in key:
        expires = time.monotonic() + PREVIEW_FOUND_TTL
        _previews[(str(settings.media_root), key)] = (False, expires)


def remove(keys: list[str], *, base: Path | None = None) -> None:
    """실패한 삭제는 운영자가 참조를 재확인할 수 있도록 키를 기록한다."""
    if settings.storage_backend == "s3":
        for key in keys:
            if not s3.allowed(key, chat=key.startswith("chat/")):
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
