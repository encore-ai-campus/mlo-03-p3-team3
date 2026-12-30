"""노출 토큰(사용자 API §6.2). 서버가 내보낸 광고인지 가시 노출·클릭·이유 요청에서 확인한다."""

import base64
import binascii
import hashlib
import hmac
import json
import time
import uuid
from typing import NamedTuple

from tmi_sns.core.config import settings

VERSION = "v1"
TTL_SECONDS = 30 * 60


class Impression(NamedTuple):
    id: str
    creative_id: int
    campaign_id: int
    user_id: int | None  # 비회원이면 None
    tag_id: int | None  # 관심 태그로 골랐을 때만
    contextual: bool = False


def _encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def _decode(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _sign(body: str) -> str:
    digest = hmac.new(settings.impression_signing_key.encode(), body.encode(), hashlib.sha256)
    return _encode(digest.digest())


def issue(
    creative_id: int,
    campaign_id: int,
    user_id: int | None,
    tag_id: int | None,
    *,
    contextual: bool = False,
) -> tuple[str, Impression]:
    seen = Impression(str(uuid.uuid4()), creative_id, campaign_id, user_id, tag_id, contextual)
    payload = {
        "i": seen.id,
        "c": creative_id,
        "m": campaign_id,
        "u": user_id,
        "t": tag_id,
        "e": int(time.time()) + TTL_SECONDS,
    }
    if contextual:
        payload["ctx"] = True
    body = f"{VERSION}.{_encode(json.dumps(payload, separators=(',', ':')).encode())}"
    return f"{body}.{_sign(body)}", seen


def read(token: str, user_id: int | None, grace: int = 0) -> Impression | None:
    """서명, 만료, 받은 회원이 모두 맞을 때만 돌려준다. grace는 만료 뒤에도 받아 줄 시간(초)."""
    if not settings.impression_signing_key:
        return None
    body, _, signature = token.rpartition(".")
    if not body.startswith(f"{VERSION}.") or not hmac.compare_digest(
        signature.encode(), _sign(body).encode()
    ):
        return None
    try:
        data = json.loads(_decode(body.partition(".")[2]))
    except (ValueError, binascii.Error):
        return None
    if data["e"] + grace < time.time() or data["u"] != user_id:
        return None
    return Impression(data["i"], data["c"], data["m"], data["u"], data["t"], data.get("ctx", False))
