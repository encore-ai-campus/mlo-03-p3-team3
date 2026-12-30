"""환경 설정. 비밀값은 환경 변수로만 받는다(BE-CORE-02)."""

from dataclasses import dataclass, field
from os import getenv

from tmi_admin.core.s3 import S3, validate_template


def _bool(name: str, default: bool) -> bool:
    value = getenv(name)
    if value is None or value == "":
        return default
    if value.lower() in {"1", "true", "yes", "on"}:
        return True
    if value.lower() in {"0", "false", "no", "off"}:
        return False
    raise RuntimeError(f"환경 변수 {name}는 1 또는 0이어야 합니다: {value!r}")


def _int(name: str, default: int) -> int:
    value = getenv(name)
    if value is None or value == "":
        return default
    try:
        return int(value)
    except ValueError as error:
        raise RuntimeError(f"환경 변수 {name}는 정수여야 합니다: {value!r}") from error


def _list(name: str) -> list[str]:
    return [item.strip().rstrip("/") for item in getenv(name, "").split(",") if item.strip()]


@dataclass
class Settings:
    database_url: str | None = None
    ad_mart_root: str | None = None
    session_cookie_name: str = "tmi_session"
    session_ttl_days: int = 14
    cookie_secure: bool = True
    allowed_origins: list[str] = field(default_factory=list)
    storage_backend: str = "local"
    s3: S3 | None = field(default=None, repr=False)
    media_root: str | None = None
    media_url_prefix: str = "/media/"
    post_media_path: str = "posts/{year}/{month}/{uuid}.{ext}"
    media_serve_local: bool = False
    creator_growth_enabled: bool = False
    creator_min_active_weeks: int = 6


def load_settings() -> Settings:
    settings = Settings(
        database_url=getenv("DATABASE_URL") or None,
        ad_mart_root=getenv("AD_MART_ROOT") or None,
        session_ttl_days=_int("SESSION_TTL_DAYS", 14),
        session_cookie_name=getenv("SESSION_COOKIE_NAME", "tmi_session"),
        cookie_secure=_bool("COOKIE_SECURE", True),
        allowed_origins=_list("ALLOWED_ORIGINS"),
        storage_backend=getenv("STORAGE_BACKEND") or "local",
        media_root=getenv("MEDIA_ROOT") or None,
        media_url_prefix=getenv("MEDIA_URL_PREFIX") or "/media/",
        post_media_path=getenv("POST_MEDIA_PATH") or "posts/{year}/{month}/{uuid}.{ext}",
        media_serve_local=_bool("MEDIA_SERVE_LOCAL", False),
        creator_growth_enabled=_bool("CREATOR_GROWTH_ENABLED", False),
        creator_min_active_weeks=_int("CREATOR_MIN_ACTIVE_WEEKS", 6),
    )
    if settings.session_ttl_days < 1:
        raise RuntimeError("SESSION_TTL_DAYS는 1 이상이어야 합니다.")
    if not 0 <= settings.creator_min_active_weeks <= 8:
        raise RuntimeError("CREATOR_MIN_ACTIVE_WEEKS는 0~8이어야 합니다.")
    if not settings.media_url_prefix.endswith("/"):
        settings.media_url_prefix += "/"
    if settings.storage_backend == "s3":
        if settings.media_url_prefix != "/media/":
            raise RuntimeError("S3 공개 경로는 /media/를 사용하세요.")
        validate_template(settings.post_media_path, "posts/")
        settings.s3 = S3.from_env()
    elif settings.storage_backend != "local":
        raise RuntimeError("STORAGE_BACKEND는 local 또는 s3여야 합니다.")
    return settings


settings = load_settings()
