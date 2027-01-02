"""환경 설정. 비밀값은 환경 변수로만 받는다(BE-CORE-02)."""

from dataclasses import dataclass, field
from os import getenv

from tmi_sns.core.s3 import S3, validate_template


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
    # DB가 없으면 /api/health만 동작하고 DB를 쓰는 API는 503을 보낸다.
    database_url: str | None = None
    search_backend: str = "mariadb"
    search_directory_enabled: bool = False
    elasticsearch_url: str = ""
    elasticsearch_post_index: str = "tmi-posts-v1"
    elasticsearch_api_key: str = field(default="", repr=False)
    elasticsearch_ca_cert: str | None = None
    elasticsearch_timeout_seconds: int = 2
    search_db_fallback_enabled: bool = False
    search_corrections_version: str = "v2"
    session_cookie_name: str = "tmi_session"
    session_ttl_days: int = 14
    # 로컬 http 개발에서만 0으로 끈다. 운영은 HTTPS라 기본값 1을 유지한다.
    cookie_secure: bool = True
    # 같은 출처(Origin의 호스트 == Host 헤더)는 항상 허용하고, 그 밖의 출처만 이 목록으로 허용한다.
    allowed_origins: list[str] = field(default_factory=list)
    # 행동 이벤트를 보낼 Kafka. 없으면 표준 출력에 남긴다.
    kafka_bootstrap_servers: str = ""
    # 서버 관리자가 정한 접속 방식. 계정이 필요 없으면 PLAINTEXT나 SSL.
    kafka_security_protocol: str = "PLAINTEXT"
    kafka_sasl_mechanism: str = "SCRAM-SHA-512"
    kafka_username: str = ""
    kafka_password: str = field(default="", repr=False)
    # 직접 만든 인증서를 쓸 때 그 CA 파일
    kafka_ca_file: str | None = None
    # CDC 전환 후에도 기존 발행기가 이 번호 전의 잔량과 다른 유형을 보낸다.
    outbox_cdc_min_id: int = 0
    # 이 번호부터는 모든 유형을 Debezium이 보낸다. 0이면 위 경계의 지정 유형만 넘긴다.
    outbox_cdc_all_min_id: int = 0
    activity_outbox_enabled: bool = False
    account_nickname_outbox_enabled: bool = False
    # 광고 노출(#224)과 검색 행동(#408)의 서명 키. 없으면 광고와 검색 추적 토큰을 발급하지 않는다.
    impression_signing_key: str = field(default="", repr=False)
    # 추천 인기 글 점수에 체류 시간을 반영하는 정도(%)(#260). 0이면 쓰지 않고 DB도 읽지 않는다.
    feed_dwell_percent: int = 0
    # 추천 글 점수에 회원의 관심도를 반영하는 정도(%)(#429). 0이면 쓰지 않고 DB도 읽지 않는다.
    feed_interest_percent: int = 10
    # 관심사 광고의 새 규칙을 쓰는 회원 비율(%). A/B 비교가 끝날 때까지 바꾸지 않는다.
    # 0이면 모두 전 규칙이다.
    ad_like_ratio_percent: int = 50
    # 사진 저장소(BE-MED). MEDIA_ROOT가 없으면 업로드 API가 503을 보낸다.
    # Blue/Green 두 서버가 같은 사진을 보려면 MEDIA_ROOT는 NFS 같은 공용 디렉터리여야 한다.
    storage_backend: str = "local"
    s3: S3 | None = field(default=None, repr=False)
    media_root: str | None = None
    chat_media_root: str | None = None
    media_url_prefix: str = "/media/"
    # 업로드 시점에는 게시물 번호가 없으므로 기본 경로에 {post_id}를 쓰지 않는다(handoff §3 선택 2).
    post_media_path: str = "posts/{year}/{month}/{uuid}.{ext}"
    profile_media_path: str = "profiles/{user_id}/{uuid}.{ext}"
    # 로컬 개발 전용: FastAPI가 /media/를 직접 제공한다. 운영은 Nginx가 제공하므로 0.
    media_serve_local: bool = False


def _check_kafka(settings: Settings) -> None:
    """잘못 넣은 값은 이벤트가 조용히 버려지는 대신 서버를 켤 때 알린다."""
    protocol = settings.kafka_security_protocol
    if protocol not in ("PLAINTEXT", "SSL", "SASL_PLAINTEXT", "SASL_SSL"):
        raise RuntimeError(
            "KAFKA_SECURITY_PROTOCOL은 PLAINTEXT, SSL, SASL_PLAINTEXT, SASL_SSL 중 하나여야 합니다."
        )
    if settings.kafka_sasl_mechanism not in ("PLAIN", "SCRAM-SHA-256", "SCRAM-SHA-512"):
        raise RuntimeError(
            "KAFKA_SASL_MECHANISM은 PLAIN, SCRAM-SHA-256, SCRAM-SHA-512 중 하나여야 합니다."
        )
    login = bool(settings.kafka_username), bool(settings.kafka_password)
    if protocol.startswith("SASL_") and not all(login):
        raise RuntimeError("Kafka에 로그인하려면 KAFKA_USERNAME과 KAFKA_PASSWORD가 필요합니다.")
    if not protocol.startswith("SASL_") and any(login):
        raise RuntimeError(
            "KAFKA_USERNAME이나 KAFKA_PASSWORD를 쓰려면 KAFKA_SECURITY_PROTOCOL을 "
            "SASL_PLAINTEXT 또는 SASL_SSL로 바꿔야 합니다."
        )


def load_settings() -> Settings:
    settings = Settings(
        database_url=getenv("DATABASE_URL") or None,
        search_backend=getenv("SEARCH_BACKEND") or "mariadb",
        search_directory_enabled=_bool("SEARCH_DIRECTORY_ENABLED", False),
        elasticsearch_url=(getenv("ELASTICSEARCH_URL") or "").rstrip("/"),
        elasticsearch_post_index=getenv("ELASTICSEARCH_POST_INDEX") or "tmi-posts-v1",
        elasticsearch_api_key=getenv("ELASTICSEARCH_API_KEY") or "",
        elasticsearch_ca_cert=getenv("ELASTICSEARCH_CA_CERT") or None,
        elasticsearch_timeout_seconds=_int("ELASTICSEARCH_TIMEOUT_SECONDS", 2),
        search_db_fallback_enabled=_bool("SEARCH_DB_FALLBACK_ENABLED", False),
        search_corrections_version=getenv("SEARCH_CORRECTIONS_VERSION", "v2"),
        session_ttl_days=_int("SESSION_TTL_DAYS", 14),
        session_cookie_name=getenv("SESSION_COOKIE_NAME", "tmi_session"),
        cookie_secure=_bool("COOKIE_SECURE", True),
        allowed_origins=_list("ALLOWED_ORIGINS"),
        kafka_bootstrap_servers=getenv("KAFKA_BOOTSTRAP_SERVERS") or "",
        kafka_security_protocol=getenv("KAFKA_SECURITY_PROTOCOL") or "PLAINTEXT",
        kafka_sasl_mechanism=getenv("KAFKA_SASL_MECHANISM") or "SCRAM-SHA-512",
        kafka_username=getenv("KAFKA_USERNAME") or "",
        kafka_password=getenv("KAFKA_PASSWORD") or "",
        kafka_ca_file=getenv("KAFKA_CA_FILE") or None,
        outbox_cdc_min_id=_int("OUTBOX_CDC_MIN_ID", 0),
        outbox_cdc_all_min_id=_int("OUTBOX_CDC_ALL_MIN_ID", 0),
        activity_outbox_enabled=_bool("ACTIVITY_OUTBOX_ENABLED", False),
        account_nickname_outbox_enabled=_bool("ACCOUNT_NICKNAME_OUTBOX_ENABLED", False),
        impression_signing_key=getenv("IMPRESSION_SIGNING_KEY") or "",
        feed_dwell_percent=_int("FEED_DWELL_PERCENT", 0),
        feed_interest_percent=_int("FEED_INTEREST_PERCENT", 10),
        ad_like_ratio_percent=_int("AD_LIKE_RATIO_PERCENT", 50),
        storage_backend=getenv("STORAGE_BACKEND") or "local",
        media_root=getenv("MEDIA_ROOT") or None,
        chat_media_root=getenv("CHAT_MEDIA_ROOT") or None,
        media_url_prefix=getenv("MEDIA_URL_PREFIX") or "/media/",
        post_media_path=getenv("POST_MEDIA_PATH") or "posts/{year}/{month}/{uuid}.{ext}",
        profile_media_path=getenv("PROFILE_MEDIA_PATH") or "profiles/{user_id}/{uuid}.{ext}",
        media_serve_local=_bool("MEDIA_SERVE_LOCAL", False),
    )
    if settings.search_backend not in ("mariadb", "elasticsearch"):
        raise RuntimeError("SEARCH_BACKEND는 mariadb 또는 elasticsearch여야 합니다.")
    if settings.elasticsearch_timeout_seconds < 1:
        raise RuntimeError("ELASTICSEARCH_TIMEOUT_SECONDS는 1 이상이어야 합니다.")
    if settings.session_ttl_days < 1:
        raise RuntimeError("SESSION_TTL_DAYS는 1 이상이어야 합니다.")
    if not 0 <= settings.outbox_cdc_min_id < 2**64:
        raise RuntimeError("OUTBOX_CDC_MIN_ID는 BIGINT UNSIGNED 범위여야 합니다.")
    if settings.outbox_cdc_all_min_id and not (
        0 < settings.outbox_cdc_min_id <= settings.outbox_cdc_all_min_id < 2**64
    ):
        raise RuntimeError("OUTBOX_CDC_ALL_MIN_ID는 OUTBOX_CDC_MIN_ID 이상이어야 합니다.")
    if not 0 <= settings.feed_dwell_percent <= 50:
        raise RuntimeError("FEED_DWELL_PERCENT는 0부터 50까지여야 합니다.")
    if not 0 <= settings.feed_interest_percent <= 50:
        raise RuntimeError("FEED_INTEREST_PERCENT는 0부터 50까지여야 합니다.")
    if not 0 <= settings.ad_like_ratio_percent <= 100:
        raise RuntimeError("AD_LIKE_RATIO_PERCENT는 0부터 100까지여야 합니다.")
    if 0 < len(settings.impression_signing_key) < 32:
        raise RuntimeError("IMPRESSION_SIGNING_KEY는 32자 이상이어야 합니다.")
    _check_kafka(settings)
    if not settings.media_url_prefix.endswith("/"):
        settings.media_url_prefix += "/"
    if settings.storage_backend == "s3":
        if settings.media_url_prefix != "/media/":
            raise RuntimeError("S3 공개 경로는 /media/를 사용하세요.")
        validate_template(settings.post_media_path, "posts/")
        validate_template(settings.profile_media_path, "profiles/")
        settings.s3 = S3.from_env()
    elif settings.storage_backend != "local":
        raise RuntimeError("STORAGE_BACKEND는 local 또는 s3여야 합니다.")
    return settings


settings = load_settings()
