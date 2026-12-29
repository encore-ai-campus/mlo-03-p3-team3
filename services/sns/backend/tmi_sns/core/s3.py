"""독립 배포하는 세 백엔드의 공통 S3 계약. 사본 일치는 교차 테스트로 확인한다."""

import os
import re
from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path
from urllib.parse import urlsplit

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

ERRORS = (BotoCoreError, ClientError, OSError)
# 과거 수입 파일은 월 폴더 밑에 게시물 번호가 한 단계 더 있다.
_PUBLIC = re.compile(
    r"(?:posts/(?:[0-9]{4}/(?:0[1-9]|1[0-2])/(?:(?:pending|[0-9]+)/)?)?|profiles/[0-9]+/)"
    r"[a-zA-Z0-9_-]+\.(?i:webp|jpg|jpeg|png|gif|avif|mp4|webm)",
    re.ASCII,
)
_PRIVATE = re.compile(r"chat/[a-zA-Z0-9_-]+\.(?:webp|mp4)")


def allowed(key: str, *, chat: bool = False) -> bool:
    return bool((_PRIVATE if chat else _PUBLIC).fullmatch(key)) and len(key) <= 255


def validate_template(template: str, prefix: str) -> None:
    try:
        key = template.format(
            year="2026", month="01", user_id=1, post_id="pending", uuid="a" * 32, ext="webp"
        ).lstrip("/")
    except (ValueError, KeyError, AttributeError, IndexError):
        raise RuntimeError("미디어 키 형식 오류") from None
    if not (
        allowed(key)
        and key.startswith(prefix)
        and "{uuid}" in template
        and key.endswith(".webp")
        and not key.endswith("_t480.webp")
    ):
        raise RuntimeError("S3에 사용할 수 없는 미디어 키 형식")


@dataclass(frozen=True)
class S3:
    endpoint: str
    bucket: str
    region: str
    access: str = field(repr=False)
    secret: str = field(repr=False)
    ca: str | None = None

    @classmethod
    def from_env(cls, endpoint=None, bucket=None):
        cfg = cls(
            endpoint or os.getenv("S3_ENDPOINT_URL", ""),
            bucket or os.getenv("S3_BUCKET", ""),
            os.getenv("S3_REGION", "us-east-1"),
            os.getenv("S3_ACCESS_KEY_ID", ""),
            os.getenv("S3_SECRET_ACCESS_KEY", ""),
            os.getenv("S3_CA_BUNDLE") or None,
        )
        if not all(
            x.strip() for x in (cfg.access, cfg.secret, cfg.region, cfg.bucket, cfg.endpoint)
        ):
            raise RuntimeError("S3 주소·버킷·리전·접근 키 설정이 필요합니다.")
        try:
            url = urlsplit(cfg.endpoint)
            port = url.port
        except ValueError:
            raise RuntimeError("S3_ENDPOINT_URL 형식 오류") from None
        if (
            url.scheme not in ("http", "https")
            or not url.hostname
            or url.username is not None
            or port in (0, 9001)
            or url.query
            or url.fragment
            or url.path not in ("", "/")
            or re.search(r"[\s%\\]", cfg.endpoint)
            or not re.fullmatch(r"[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]", cfg.bucket)
            or ".." in cfg.bucket
            or not re.fullmatch(r"[a-z0-9-]+", cfg.region)
        ):
            raise RuntimeError("S3 API 주소, 버킷 또는 리전 형식 오류")
        if cfg.ca and not Path(cfg.ca).is_file():
            raise RuntimeError("S3_CA_BUNDLE 인증서 파일을 확인하세요.")
        return cfg

    @cached_property
    def _client(self):
        return boto3.session.Session().client(
            "s3",
            endpoint_url=self.endpoint,
            region_name=self.region,
            aws_access_key_id=self.access,
            aws_secret_access_key=self.secret,
            verify=self.ca or True,
            config=Config(
                signature_version="s3v4",
                s3={"addressing_style": "path"},
                connect_timeout=3,
                read_timeout=10,
                retries={"mode": "standard", "total_max_attempts": 3},
                request_checksum_calculation="when_required",
            ),
        )

    def client(self):
        return self._client

    def put(self, key, body, mime):
        return self.client().put_object(
            Bucket=self.bucket, Key=key, Body=body, ContentType=mime, IfNoneMatch="*"
        )

    def delete(self, key):
        self.client().delete_object(Bucket=self.bucket, Key=key)
