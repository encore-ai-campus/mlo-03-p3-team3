"""API와 일괄 색인 작업에서 공통으로 쓰는 Elasticsearch 연결 설정."""

import re
import ssl
from urllib.parse import urlsplit

import httpx2

from tmi_sns.core.config import settings


def connect(index: str, *, timeout: int) -> httpx2.Client:
    if not re.fullmatch(r"[a-z0-9][a-z0-9._-]{0,254}", index):
        raise ValueError("단일 인덱스 또는 별칭을 지정하세요.")
    url = urlsplit(settings.elasticsearch_url)
    if (
        url.scheme not in ("http", "https")
        or not url.hostname
        or url.username is not None
        or url.query
        or url.fragment
    ):
        raise ValueError("인증 정보가 없는 ELASTICSEARCH_URL을 설정하세요.")
    headers = {}
    if settings.elasticsearch_api_key:
        if url.scheme != "https":
            raise ValueError("Elasticsearch API 키를 사용할 때는 HTTPS가 필요합니다.")
        headers["Authorization"] = f"ApiKey {settings.elasticsearch_api_key}"
    return httpx2.Client(
        base_url=f"{settings.elasticsearch_url}/{index}/",
        headers=headers,
        verify=ssl.create_default_context(cafile=settings.elasticsearch_ca_cert),
        timeout=timeout,
        trust_env=False,
    )
