"""구글에서 지금 많이 찾는 검색어를 읽는다. 기사 주소와 사진은 읽지 않는다.

뉴스 제목은 무슨 일로 뜬 검색어인지 가릴 때만 메모리에서 쓰고, 어디에도 저장하지 않는다.
"""

import re
import unicodedata
from datetime import UTC, date
from email.utils import parsedate_to_datetime
from typing import NamedTuple
from urllib.request import Request, urlopen
from xml.etree import ElementTree

from search_trend import KST

RSS = "https://trends.google.com/trending/rss?geo=KR"
HT = "{https://trends.google.com/trending/rss}"
MAX_BYTES, MAX_TERM = 2_000_000, 50


class Mark(NamedTuple):
    provider: str
    term: str
    day: date
    value: float
    about: tuple[str, ...] = ()  # 뉴스 제목. 저장하지 않는다


def read_rss(body: bytes) -> list[Mark]:
    """검색어와 '1000+' 같은 어림 검색 수. 날짜는 뜨기 시작한 한국 날짜다."""
    if b"<!DOCTYPE" in body or b"<!ENTITY" in body:
        raise ValueError("RSS에 있을 수 없는 선언이 있다")
    marks = {}
    for item in ElementTree.fromstring(body).findall("./channel/item"):
        title = unicodedata.normalize("NFKC", item.findtext("title") or "")
        term = re.sub(r"\s+", " ", title).strip().lower()
        traffic = re.fullmatch(r"([\d,]+)\+?", (item.findtext(f"{HT}approx_traffic") or "").strip())
        started = item.findtext("pubDate")
        if not (term and len(term) <= MAX_TERM and traffic and started):
            continue
        day = (parsedate_to_datetime(started).astimezone(UTC) + KST).date()
        about = tuple(text for node in item.iter(f"{HT}news_item_title") if (text := node.text))
        mark = Mark("google_trending", term, day, float(traffic[1].replace(",", "")), about)
        if mark.value > 0:
            marks[term, day] = max(mark, marks.get((term, day), mark), key=lambda m: m.value)
    if not marks:
        raise ValueError("RSS에서 검색어를 하나도 읽지 못했다. 형식이 바뀌었는지 확인한다")
    return list(marks.values())


def google() -> list[Mark]:
    request = Request(RSS, headers={"User-Agent": "trend-collector/1.0"})
    with urlopen(request, timeout=15) as response:
        return read_rss(response.read(MAX_BYTES))
