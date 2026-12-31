"""광고 링크만 넣으면 그 사이트의 제목·설명·대표 사진을 가져온다 (#221).

광고주가 적은 주소로 서버가 직접 접속하므로 내부망으로 가는 길을 막는다.
이름을 한 번 풀어 모두 공인 주소인지 본 뒤 그 주소로만 연결한다.
다른 곳으로 옮겨 가면 다시 확인한다.
"""

import http.client
import ipaddress
import re
import socket
import ssl
import threading
import time
from html.parser import HTMLParser
from urllib.parse import quote, urljoin, urlsplit

from fastapi import APIRouter
from pydantic import BaseModel

from tmi_advertiser.common.deps import ActiveUser, Db
from tmi_advertiser.common.ratelimit import limiter
from tmi_advertiser.core.errors import AppError
from tmi_advertiser.modules.ads.access import CurrentAdvertiser
from tmi_advertiser.modules.ads.schemas import Body, Link, https
from tmi_advertiser.modules.media import images, service

router = APIRouter(prefix="/api/advertiser", tags=["advertiser"])

PAGE_BYTES = 512 * 1024
MAX_HOPS = 4
SECONDS = 6
# 느린 사이트가 요청 처리 자리를 다 차지하지 않도록 프로세스당 동시에 두 개까지만 가져온다.
_SLOTS = threading.BoundedSemaphore(2)
_TLS = ssl.create_default_context()
# 같은 주소를 잇달아 읽으면 막는 사이트가 있다. 한 번 읽은 내용은 한 시간 동안 다시 쓴다.
KEEP_SECONDS = 3600
KEEP_PAGES = 64
KEEP_PHOTO_BYTES = 2 * 1024 * 1024
_KEPT: dict[str, tuple[float, str, str, bytes | None]] = {}
_KEPT_LOCK = threading.Lock()


class LinkPreviewRequest(Body):
    url: Link


class LinkPreview(BaseModel):
    """찾지 못한 항목은 비어 있다. 광고주가 고쳐 쓰고 심사도 그대로 받는다."""

    headline: str
    body: str
    media_id: int | None
    image_url: str | None


def unreachable() -> AppError:
    return AppError(
        422,
        "LINK_UNREADABLE",
        "이 주소에서 내용을 가져오지 못했어요. 주소를 확인하거나 직접 적어 주세요.",
    )


def refused() -> AppError:
    """봇을 막는 사이트. 다시 눌러도 같으므로 직접 적으라고 알린다."""
    return AppError(
        422,
        "LINK_REFUSED",
        "이 사이트는 자동으로 내용을 가져가지 못하게 막아 두었어요. "
        "제목·설명·사진을 직접 넣어 주세요.",
    )


def _public_address(host: str) -> str:
    """하나라도 공인 주소가 아니면 쓰지 않는다."""
    found = {row[4][0] for row in socket.getaddrinfo(host, 443, socket.AF_INET, socket.SOCK_STREAM)}
    addresses = [ipaddress.ip_address(value) for value in found]
    if not addresses or any(not a.is_global or a.is_multicast for a in addresses):
        raise unreachable()
    return str(addresses[0])


class _Pinned(http.client.HTTPSConnection):
    """확인한 주소로만 연결한다. 인증서는 원래 이름으로 검사한다."""

    def __init__(self, host: str, address: str, timeout: float) -> None:
        super().__init__(host, 443, timeout=timeout, context=_TLS)
        self._address = address

    def connect(self) -> None:
        raw = socket.create_connection((self._address, 443), self.timeout)
        try:
            self.sock = _TLS.wrap_socket(raw, server_hostname=self.host)
        except BaseException:
            raw.close()
            raise


def _get(url: str, limit: int, kind: str, until: float) -> tuple[bytes, str, str]:
    """(내용, Content-Type, 마지막 주소). limit보다 길면 앞부분만 읽는다."""
    for _ in range(MAX_HOPS):
        parts = urlsplit(https(url))
        left = until - time.monotonic()
        if parts.port not in (None, 443) or left <= 0:
            raise unreachable()
        connection = _Pinned(parts.hostname, _public_address(parts.hostname), left)
        # 조금씩 흘려보내는 사이트도 정한 시간에 끊는다.
        timer = threading.Timer(left, _cut, (connection,))
        timer.start()
        try:
            path = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
            headers = {
                "User-Agent": "TMI-LinkPreview/1.0",
                "Accept": kind,
                "Accept-Encoding": "identity",
            }
            # 한글 주소는 %로 바꾸고 이미 바뀐 것은 그대로 둔다.
            connection.request("GET", quote(path, safe="/%?:@!$&'()*+,;=~"), headers=headers)
            response = connection.getresponse()
            if response.status in (301, 302, 303, 307, 308):
                url = urljoin(url, response.getheader("Location", ""))
                continue
            if response.status in (401, 403, 429):
                raise refused()
            content_type = response.getheader("Content-Type", "").lower()
            if response.status != 200 or not content_type.startswith(kind.split("*")[0]):
                raise unreachable()
            return response.read(limit), content_type, url
        finally:
            timer.cancel()
            connection.close()
    raise unreachable()


def _cut(connection: http.client.HTTPConnection) -> None:
    try:
        if connection.sock:
            connection.sock.shutdown(socket.SHUT_RDWR)
    except OSError:
        pass


class _Head(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.found: dict[str, str] = {}
        self._in_title = False

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if tag == "meta":
            name = (values.get("property") or values.get("name") or "").lower()
            if values.get("content"):
                self.found.setdefault(name, values["content"])
        # 그림(svg) 안의 title은 앞에서 찾은 문서 제목을 덮지 않는다.
        self._in_title = tag == "title" and "title" not in self.found

    def handle_data(self, data):
        if self._in_title:
            self.found["title"] = data
            self._in_title = False

    def first(self, *names: str) -> str:
        return next((self.found[name] for name in names if self.found.get(name)), "")


def _decode(data: bytes, content_type: str) -> str:
    named = re.search(r"charset=[\"']?([\w-]+)", content_type) or re.search(
        rb"charset=[\"']?([\w-]+)", data[:4096], re.I
    )
    name = named[1] if named else "utf-8"
    try:
        return data.decode(name.decode() if isinstance(name, bytes) else name, "replace")
    except LookupError:
        return data.decode("utf-8", "replace")


def _short(text: str, limit: int) -> str:
    text = " ".join("".join(c if c.isprintable() else " " for c in text).split())
    # 화면의 글자 수 세기(UTF-16)에 맞춘다. 이모지는 두 글자로 센다.
    data = text.encode("utf-16-le")
    if len(data) <= limit * 2:
        return text
    return data[: (limit - 1) * 2].decode("utf-16-le", "ignore").rstrip() + "…"


def read_page(url: str, until: float) -> tuple[str, str, str]:
    """(제목, 설명, 대표 사진 주소)"""
    data, content_type, final = _get(url, PAGE_BYTES, "text/html", until)
    head = _Head()
    head.feed(_decode(data, content_type))
    image = head.first("og:image:secure_url", "og:image", "twitter:image")
    return (
        _short(head.first("og:title", "twitter:title", "title"), 40),
        _short(head.first("og:description", "twitter:description", "description"), 200),
        urljoin(final, image) if image else "",
    )


# 접속·인증서·응답 형식 오류. ValueError는 주소가 https가 아니거나 잘못된 경우다.
_FAILED = (OSError, http.client.HTTPException, ValueError)


def _read_twice(url: str, until: float) -> tuple[str, str, str]:
    """연결이 끊기거나 늦은 것은 잠깐의 문제일 수 있어 남은 시간 안에서 한 번 더 읽는다."""
    try:
        return read_page(url, until)
    except (OSError, http.client.HTTPException):
        return read_page(url, until)


def _kept(url: str) -> tuple[str, str, bytes | None] | None:
    with _KEPT_LOCK:
        row = _KEPT.get(url)
        if row and row[0] > time.monotonic():
            return row[1:]
        _KEPT.pop(url, None)
    return None


def _keep(url: str, headline: str, body: str, photo: bytes | None) -> None:
    """큰 사진은 메모리를 아끼려고 남기지 않는다. 그 주소는 다음에도 새로 읽는다."""
    if photo and len(photo) > KEEP_PHOTO_BYTES:
        return
    with _KEPT_LOCK:
        if url not in _KEPT and len(_KEPT) >= KEEP_PAGES:
            _KEPT.pop(next(iter(_KEPT)))
        _KEPT[url] = (time.monotonic() + KEEP_SECONDS, headline, body, photo)


def _read(url: str) -> tuple[str, str, bytes | None]:
    """(제목, 설명, 사진). 바깥 사이트에 접속한다."""
    if not _SLOTS.acquire(timeout=SECONDS):
        raise AppError(503, "LINK_BUSY", "다른 링크를 읽는 중이에요. 잠시 후 다시 시도해 주세요.")
    try:
        until = time.monotonic() + SECONDS
        try:
            headline, body, image = _read_twice(url, until)
        except _FAILED:
            raise unreachable() from None
        # 사진은 없어도 된다. 광고주가 따로 올릴 수 있다.
        photo = None
        if image:
            try:
                photo = _get(image, images.MAX_BYTES + 1, "image/*", until)[0]
            except (*_FAILED, AppError):
                pass
    finally:
        _SLOTS.release()
    if headline or body or photo:
        _keep(url, headline, body, photo)
    return headline, body, photo


@router.post("/link-preview", response_model=LinkPreview)
def link_preview(
    payload: LinkPreviewRequest, user: ActiveUser, advertiser: CurrentAdvertiser, db: Db
) -> LinkPreview:
    limiter.consume(f"link-preview:{user.id}", 10, 60)
    # 바깥 사이트를 기다리는 동안 DB 연결을 붙잡지 않는다.
    db.commit()
    headline, body, photo = _kept(payload.url) or _read(payload.url)
    media = None
    if photo:
        try:
            media = service.upload(db, user, photo, square=True)
        except AppError as error:
            if error.status_code >= 500:
                raise
    if not (headline or body or media):
        raise unreachable()
    return LinkPreview(
        headline=headline,
        body=body,
        media_id=media.media_id if media else None,
        image_url=media.url if media else None,
    )
