"""광고 링크에서 제목·설명·사진을 가져오되 내부망에는 접속하지 않는다 (#221)."""

import io
import socket
import time

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from tests.ads.test_self_serve import SITE, advertiser, brand, manager, ok, site  # noqa: F401
from tmi_advertiser.common.ratelimit import limiter
from tmi_advertiser.core.config import settings
from tmi_advertiser.main import app
from tmi_advertiser.modules.ads import link_preview

URL = "https://shop.example/item"
PAGE = """<html><head><title>문서 제목</title>
<meta property="og:title" content="겨울 &amp; 니트"><meta name="description" content="따뜻한
 니트"><meta property="og:image" content="/cover.png"></head><body>본문</body></html>"""


@pytest.fixture(autouse=True)
def fresh(tmp_path, monkeypatch):
    limiter.reset()
    link_preview._KEPT.clear()
    monkeypatch.setattr(settings, "media_root", str(tmp_path))


def png() -> bytes:
    data = io.BytesIO()
    Image.new("RGB", (60, 40), "navy").save(data, "PNG")
    return data.getvalue()


class Web:
    """주소마다 정해 둔 답을 주는 가짜 바깥 사이트. 접속한 곳을 적어 둔다."""

    def __init__(self, monkeypatch, pages: dict, names: dict | None = None):
        self.asked, web = [], self

        def look_up(host, *_):
            addresses = (names or {}).get(host, ["93.184.216.34"])
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, 443)) for ip in addresses]

        class Connection:
            sock = None

            def __init__(self, host, address, timeout):
                self.host = host

            def request(self, method, path, headers):
                self.url = f"https://{self.host}{path}"
                web.asked.append(self.url)

            def getresponse(self):
                self.status, self.headers, self.data = pages[self.url]
                return self

            def getheader(self, name, default=None):
                return self.headers.get(name, default)

            def read(self, limit):
                return self.data[:limit]

            def close(self):
                pass

        monkeypatch.setattr(link_preview.socket, "getaddrinfo", look_up)
        monkeypatch.setattr(link_preview, "_Pinned", Connection)


def html(text: str, content_type: str = "text/html; charset=utf-8", encoding: str = "utf-8"):
    return 200, {"Content-Type": content_type}, text.encode(encoding)


def moved(to: str):
    return 302, {"Location": to}, b""


def ask(site, url=URL):  # noqa: F811
    return site.post(f"{SITE}/link-preview", json={"url": url})


def test_fills_title_text_and_photo(site, monkeypatch, tmp_path):  # noqa: F811
    cover = (200, {"Content-Type": "image/png"}, png())
    Web(monkeypatch, {URL: html(PAGE), "https://shop.example/cover.png": cover})
    found = ok(ask(site))
    assert (found["headline"], found["body"]) == ("겨울 & 니트", "따뜻한 니트")
    assert found["media_id"] and found["image_url"]
    # 60x40 사진의 위아래를 채워 정사각형으로 만든다.
    [saved] = [path for path in tmp_path.rglob("*.webp") if not path.stem.endswith("_t480")]
    with Image.open(saved) as image:
        assert image.size == (60, 60)


def test_page_without_photo_still_fills_text(site, monkeypatch):  # noqa: F811
    broken = (404, {"Content-Type": "text/html"}, b"")
    Web(monkeypatch, {URL: html(PAGE), "https://shop.example/cover.png": broken})
    found = ok(ask(site))
    assert (found["headline"], found["media_id"]) == ("겨울 & 니트", None)


def test_long_text_is_cut_and_old_korean_encoding_is_read(monkeypatch):
    text = f"<meta charset=euc-kr><title>{'가' * 60}</title>"
    Web(monkeypatch, {URL: html(text, "text/html", "euc-kr")})
    title, body, image = link_preview.read_page(URL, time.monotonic() + 5)
    assert (title, body, image) == ("가" * 39 + "…", "", "")
    assert link_preview._short("🖖" * 21, 40) == "🖖" * 19 + "…"


@pytest.mark.parametrize(
    "address",
    ["127.0.0.1", "10.0.0.5", "192.168.0.10", "172.16.0.1", "169.254.169.254", "100.64.0.1"],
)
def test_never_connects_to_a_private_address(site, monkeypatch, address):  # noqa: F811
    """이름 하나에 공인·사설 주소가 섞여 있어도, 옮겨 간 곳이 사설이어도 접속하지 않는다."""
    names = {"in.example": ["93.184.216.34", address]}
    web = Web(monkeypatch, {URL: moved("https://in.example/")}, names)
    assert ask(site, "https://in.example/").status_code == 422
    assert web.asked == []
    assert ask(site).json()["code"] == "LINK_UNREADABLE"
    assert web.asked == [URL]


@pytest.mark.parametrize(
    "page",
    [
        moved("http://shop.example/"),
        moved("https://shop.example:8443/"),
        moved("file:///etc/passwd"),
        moved(URL),
        (200, {"Content-Type": "application/json"}, b"{}"),
        (500, {"Content-Type": "text/html"}, b""),
        html("<p>제목 없음</p>"),
    ],
)
def test_unreadable_page_is_a_plain_error(site, monkeypatch, page):  # noqa: F811
    web = Web(monkeypatch, {URL: page})
    assert (ask(site).status_code, ask(site).json()["code"]) == (422, "LINK_UNREADABLE")
    assert set(web.asked) == {URL}


@pytest.mark.parametrize("status", [401, 403, 429])
def test_site_that_blocks_bots_says_to_write_it_yourself(site, monkeypatch, status):  # noqa: F811
    Web(monkeypatch, {URL: (status, {"Content-Type": "text/html"}, b"")})
    answer = ask(site)
    assert (answer.status_code, answer.json()["code"]) == (422, "LINK_REFUSED")
    assert "직접 넣어" in answer.json()["detail"]


def test_kept_page_is_reused_when_the_site_starts_blocking(site, monkeypatch):  # noqa: F811
    cover = (200, {"Content-Type": "image/png"}, png())
    pages = {URL: html(PAGE), "https://shop.example/cover.png": cover}
    web = Web(monkeypatch, pages)
    first = ok(ask(site))
    # 한 번 읽힌 뒤부터 막는 사이트
    pages[URL] = (403, {"Content-Type": "text/html"}, b"")
    again = ok(ask(site))
    assert (again["headline"], again["body"]) == (first["headline"], first["body"])
    assert again["media_id"] and again["image_url"]
    assert web.asked.count(URL) == 1


def test_dropped_connection_is_read_once_more(site, monkeypatch):  # noqa: F811
    web = Web(monkeypatch, {URL: html("<title>제목</title>")})
    real, calls = link_preview._Pinned.getresponse, []

    def flaky(self):
        calls.append(self.url)
        if len(calls) == 1:
            raise ConnectionResetError
        return real(self)

    monkeypatch.setattr(link_preview._Pinned, "getresponse", flaky)
    assert ask(site).status_code == 200
    assert web.asked[:2] == [URL, URL]


def test_only_advertisers_and_only_so_often(site, monkeypatch):  # noqa: F811
    Web(monkeypatch, {URL: html("<title>제목</title>")})
    assert TestClient(app).post(f"{SITE}/link-preview", json={"url": URL}).status_code in (401, 403)
    assert [ask(site).status_code for _ in range(11)] == [200] * 10 + [429]
    assert ask(site, "http://shop.example").status_code == 422
