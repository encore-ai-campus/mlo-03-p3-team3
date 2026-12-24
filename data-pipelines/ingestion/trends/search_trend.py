"""네이버 검색 추이에서 지난주보다 많이 오른 주제를 고른다.

  python data-pipelines/ingestion/trends/search_trend.py --out rising.json

- 찾을 주제는 keywords.json에서 정한다. API는 인기 키워드를 알려 주지 않는다.
- API는 검색 횟수가 아니라 요청 안에서 가장 큰 값을 100으로 둔 비율을 준다. 큰 주제와 함께 물으면
  작은 주제의 변화가 묻히므로 주제마다 따로 묻고, 주제끼리는 크기를 비교하지 않는다.
- 받은 수치는 저장하지 않고 고른 주제와 증가율만 내보낸다(README.md).
- 키는 환경 변수 NAVER_API_KEY_ID, NAVER_API_KEY로 받는다.
"""

import json
import os
import time
from argparse import ArgumentParser
from collections import Counter
from collections.abc import Callable, Iterable, Iterator
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import NamedTuple
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

URL = "https://naverapihub.apigw.ntruss.com/search-trend/v1/search"
KST = timedelta(hours=9)
WEEK = timedelta(days=7)
MAX_WORDS = 20  # 주제 하나에 넣을 수 있는 검색어 수
TRIES = 3
PAUSE_SECONDS = 0.1

MIN_DAYS = 12  # 14일 중 값이 있는 날. 이보다 적으면 검색이 너무 적어 변화를 믿기 어렵다.
MIN_GROWTH = 1.3
PER_INTEREST = 2  # 한 관심사가 결과를 다 채우지 않게 한다.
MAX_PICKS = 10


class Topic(NamedTuple):
    interest: str
    name: str
    words: list[str]


class Rising(NamedTuple):
    interest: str
    topic: str
    words: list[str]
    growth: float  # 최근 7일 ÷ 그 전 7일


def load_topics(path: Path) -> list[Topic]:
    topics = [
        Topic(interest, name, words)
        for interest, group in json.loads(path.read_text(encoding="utf-8")).items()
        for name, words in group.items()
    ]
    repeated = [name for name, count in Counter(t.name for t in topics).items() if count > 1]
    if repeated:
        raise SystemExit(f"주제 이름이 겹칩니다: {', '.join(repeated)}")
    for topic in topics:
        if not 1 <= len(topic.words) <= MAX_WORDS:
            raise SystemExit(f"{topic.name}: 검색어는 1~{MAX_WORDS}개여야 합니다.")
    return topics


def ask(topic: Topic, last: date, headers: dict[str, str]) -> dict[date, float]:
    """last까지 14일의 하루 비율. 검색이 없던 날은 빠져 있다."""
    body = {
        "startDate": str(last - 2 * WEEK + timedelta(days=1)),
        "endDate": str(last),
        "timeUnit": "date",
        "keywordGroups": [{"groupName": topic.name, "keywords": topic.words}],
    }
    request = Request(
        URL, json.dumps(body).encode(), headers | {"Content-Type": "application/json"}
    )
    for left in reversed(range(TRIES)):
        try:
            with urlopen(request, timeout=10) as response:
                [result] = json.load(response)["results"]
            return {date.fromisoformat(row["period"]): row["ratio"] for row in result["data"]}
        except HTTPError as error:
            if error.code == 401:
                raise SystemExit("인증에 실패했습니다. 키와 API 권한을 확인하세요.") from None
            if error.code == 429:
                raise SystemExit("호출 한도를 넘었습니다. 나중에 다시 실행하세요.") from None
            if error.code < 500 or not left:
                raise SystemExit(f"{topic.name}: 네이버가 {error.code}로 답했습니다.") from None
        except (URLError, TimeoutError):
            if not left:
                raise SystemExit("네이버에 연결하지 못했습니다.") from None
        time.sleep(2 ** (TRIES - left))
    raise AssertionError


def growth(days: dict[date, float], last: date) -> float | None:
    """최근 7일을 그 전 7일과 비교한다. 두 기간의 요일이 같아 주말 영향이 없다."""
    before, recent = 0.0, 0.0
    for day, ratio in days.items():
        if last - WEEK < day <= last:
            recent += ratio
        elif last - 2 * WEEK < day <= last - WEEK:
            before += ratio
    if len(days) < MIN_DAYS or not before:
        return None
    return recent / before


def pick(found: Iterable[tuple[Topic, float | None]]) -> list[Rising]:
    """많이 오른 순서로 고른다."""
    rising = sorted(
        (
            Rising(t.interest, t.name, t.words, round(g, 2))
            for t, g in found
            if g and g >= MIN_GROWTH
        ),
        key=lambda r: (-r.growth, r.topic),
    )
    used: Counter = Counter()
    picks = []
    for item in rising:
        used[item.interest] += 1
        if used[item.interest] <= PER_INTEREST:
            picks.append(item)
    return picks[:MAX_PICKS]


def measure(
    topics: list[Topic], last: date, fetch: Callable[[Topic, date], dict[date, float]]
) -> Iterator[tuple[Topic, float | None]]:
    for topic in topics:
        yield topic, growth(fetch(topic, last), last)
        time.sleep(PAUSE_SECONDS)


def main() -> None:
    parser = ArgumentParser(description="지난주보다 검색이 많이 오른 주제 고르기")
    parser.add_argument("--keywords", type=Path, default=Path(__file__).with_name("keywords.json"))
    parser.add_argument("--out", type=Path, help="없으면 화면에만 보여 준다")
    args = parser.parse_args()
    topics = load_topics(args.keywords)
    try:
        headers = {
            "X-NCP-APIGW-API-KEY-ID": os.environ["NAVER_API_KEY_ID"],
            "X-NCP-APIGW-API-KEY": os.environ["NAVER_API_KEY"],
        }
    except KeyError as missing:
        raise SystemExit(f"환경 변수 {missing.args[0]}가 없습니다.") from None
    last = (datetime.now(UTC) + KST).date() - timedelta(days=1)
    picks = pick(measure(topics, last, lambda topic, day: ask(topic, day, headers)))
    print(f"{last} 기준, 주제 {len(topics)}개 중 {len(picks)}개가 올랐습니다.")
    for item in picks:
        print(f"  {item.growth:.2f}배  {item.topic} ({item.interest})")
    if args.out:
        result = {"last_day": str(last), "picks": [item._asdict() for item in picks]}
        args.out.write_text(
            json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )


if __name__ == "__main__":
    main()
