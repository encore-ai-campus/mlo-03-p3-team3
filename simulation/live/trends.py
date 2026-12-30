"""구글과 네이버의 검색 트렌드를 가상 사용자가 오늘 관심을 둘 주제로 바꾼다.

    python3 trends.py            # 지금 뜨는 주제를 골라 trends.json에 쓴다
    python3 trends.py --show     # 저장하지 않고 보기만 한다

- 주제는 keywords.json의 55개와 seasons.json(때마다 도는 주제) 안에서만 고른다. 뜬 검색어를 그대로 쓰지 않으므로 사람 이름이나 사건이 들어오지 않는다.
- 네이버는 NAVER_API_KEY_ID, NAVER_API_KEY가 있을 때만 묻는다. 받은 수치는 저장하지도 AI에 넣지도 않고, 오른 주제의 이름만 남긴다.
- 한 시간마다 받아 이틀 동안 모은다. 구글은 한 번에 열 개쯤만 주기 때문이다. 하루가 지날 때마다 세기는 반으로 준다.
- fresh.json은 구글의 새 검색어 중 일상적인 것만 골라 문장을 지어 둔 것이다. 기한이 지나면 쓰지 않는다.
"""

from __future__ import annotations

import json
import os
import random
import re
import sys
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import NamedTuple

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "data-pipelines/ingestion/trends"))
import google_trends  # noqa: E402
import search_trend  # noqa: E402

CLUSTERS = {
    "일상": "DAILY", "사진": "PHOTO", "여행": "TRAVEL", "반려동물": "PET", "그림·일러스트": "ART",
    "책·글쓰기": "BOOK", "영화·애니": "FILM", "요리·맛집": "FOOD", "음악": "MUSIC", "운동": "FITNESS",
    "자연·새·꽃": "NATURE", "IT·개발": "TECH", "커피·카페": "CAFE", "식물 가꾸기": "PLANT", "패션": "FASHION",
    "게임·인디 개발": "GAME", "공예": "CRAFT", "스포츠 관람": "SPORTS",
}  # fmt: skip
# 주제의 낱말이 들어 있어도 사건·사고 소식이면 글감으로 쓰지 않는다.
NEWS = re.compile(
    r"사고|화재|사망|숨진|추락|실종|부상|폭행|살인|살해|체포|구속|기소|재판|혐의|논란|탄핵|선거|대통령|의원|장관|시위"
    r"|참사|붕괴|지진|테러|전쟁|확진|감염|이혼|열애|결혼설|마약|음주|학폭|자살|별세|부고|리콜|파산"
)
KEEP = timedelta(hours=48)  # 이보다 오래된 트렌드는 쓰지 않는다
REFRESH, NAVER_REFRESH = (
    timedelta(hours=1),
    timedelta(hours=20),
)  # 네이버의 값은 하루에 한 번 바뀐다
HALF = timedelta(hours=24)
HEAT = (0.5, 1.6)  # 뜨는 정도에 따라 아래 비율에 곱하는 값의 범위. 세기 2가 1배다

# 아래 비율은 실제 데이터가 쌓이기 전의 가정값이다. 앞은 내 관심사일 때, 뒤는 아닐 때.
SEARCH = (0.35, 0.07)  # 하려던 검색을 뜨는 주제로 바꾸는 비율
WRITE = (0.5, 0.08)  # 쓰려던 글의 소재를 뜨는 주제로 바꾸는 비율


class Hot(NamedTuple):
    name: str
    interest: str  # 페르소나의 관심사_클러스터
    words: tuple[str, ...]
    weight: float
    source: str


def squeeze(text: str) -> str:
    return re.sub(r"\s+", "", text.lower())


def mentions(term: str, word: str) -> bool:
    """영문은 낱말이 통째로 같을 때만 같은 것으로 본다. 'help'에 'LP'가 들어 있다고 세지 않는다."""
    if word.isascii():
        return word.lower() in term.lower().split()
    return squeeze(word) in squeeze(term)


def seasons(folder: Path, today: date) -> list[tuple[search_trend.Topic, float]]:
    """요즘 때에 맞는 주제와 세기. 가장 한창인 날에 2, 앞뒤 끝으로 갈수록 0.6까지 준다."""
    out = []
    for row in read(folder / "seasons.json") or []:
        for year in (today.year - 1, today.year):
            days = []
            for key in ("from", "peak", "to"):
                month, day = map(int, row[key].split("-"))
                days.append(date(year + (row[key] < row["from"]), month, day))
            first, peak, last = days
            if first <= today <= last:
                side = (peak - first if today <= peak else last - peak).days or 1
                topic = search_trend.Topic(row["interest"], row["name"], row["words"])
                out.append((topic, 2 - 1.4 * abs((today - peak).days) / side))
    return out


def from_google(topics: list, marks: list) -> list[Hot]:
    found: dict[str, Hot] = {}
    for mark in marks:
        if NEWS.search(mark.term):
            continue
        for topic in topics:
            if any(mentions(mark.term, word) for word in (topic.name, *topic.words)):
                weight = min(3.0, 1 + mark.value / 5000)
                old = found.get(topic.name)
                if not old or old.weight < weight:
                    found[topic.name] = hot(topic, weight, "google")
    return list(found.values())


def hot(topic, weight: float, source: str) -> Hot:
    return Hot(topic.name, CLUSTERS[topic.interest], tuple(topic.words), round(weight, 2), source)


def from_naver(topics: list, env, today: datetime) -> list[Hot]:
    headers = {
        "X-NCP-APIGW-API-KEY-ID": env["NAVER_API_KEY_ID"],
        "X-NCP-APIGW-API-KEY": env["NAVER_API_KEY"],
    }
    last = (today + search_trend.KST).date() - timedelta(days=1)
    rising = search_trend.pick(
        search_trend.measure(topics, last, lambda t, day: search_trend.ask(t, day, headers))
    )
    # 증가율은 고르는 데만 쓰고 남기지 않는다.
    return [hot(topic, 2.0, "naver") for topic in rising_topics(topics, rising)]


def rising_topics(topics: list, rising: list) -> list:
    names = {item.topic for item in rising}
    return [topic for topic in topics if topic.name in names]


def gather(env=os.environ, now: datetime | None = None) -> dict:
    """한쪽이 실패해도 다른 쪽은 쓴다. 무엇이 실패했는지 함께 남긴다."""
    now = now or datetime.now(UTC)
    topics = search_trend.load_topics(Path(search_trend.__file__).with_name("keywords.json"))
    found, failed = {}, []
    known = topics + [topic for topic, _ in seasons(HERE, (now + search_trend.KST).date())]
    sources = {"google": lambda: from_google(known, google_trends.google())}
    if env.get("NAVER_API_KEY_ID") and env.get("NAVER_API_KEY"):
        sources["naver"] = lambda: from_naver(topics, env, now)
    for name, ask in sources.items():
        try:
            for item in ask():
                if item.name not in found or found[item.name].weight < item.weight:
                    found[item.name] = item
        except (Exception, SystemExit) as error:  # 트렌드가 없어도 시뮬레이션은 돈다
            failed.append(f"{name}: {type(error).__name__}")
    return {
        "made": now.isoformat(timespec="seconds"),
        "asked": sorted(sources),
        "failed": failed,
        "topics": [item._asdict() for item in found.values()],
    }


def read(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def refresh(folder: Path = HERE, now: datetime | None = None) -> None:
    """마지막으로 받은 지 한 시간이 지났으면 새로 받아 더한다. 모두 실패하면 전에 받은 것을 둔다."""
    now = now or datetime.now(UTC)
    path = folder / "trends.json"
    old = read(path)
    made = old.get("made")
    if made and now - datetime.fromisoformat(made) < REFRESH:
        return
    env, naver = dict(os.environ), old.get("naver")
    if naver and now - datetime.fromisoformat(naver) < NAVER_REFRESH:
        env.pop("NAVER_API_KEY", None)
    got = gather(env=env, now=now)
    if len(got["failed"]) >= len(got["asked"]):
        return
    if "naver" in got["asked"] and not any(text.startswith("naver") for text in got["failed"]):
        naver = got["made"]
    kept = {item["name"]: item | {"at": item.get("at", made)} for item in old.get("topics", [])}
    kept = {k: v for k, v in kept.items() if now - datetime.fromisoformat(v["at"]) < KEEP}
    for item in got["topics"]:
        before = kept.get(item["name"])
        if not before or cooled(before["weight"], before["at"], now) <= item["weight"]:
            kept[item["name"]] = item | {"at": got["made"]}
    write(path, got | {"topics": list(kept.values())} | ({"naver": naver} if naver else {}))


def cooled(weight: float, at: str, now: datetime) -> float:
    return weight * 0.5 ** ((now - datetime.fromisoformat(at)) / HALF)


def write(path: Path, content: dict) -> None:
    path.write_text(json.dumps(content, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def load(folder: Path = HERE, now: datetime | None = None) -> list[Hot]:
    """지금 쓸 수 있는 주제."""
    now, out = now or datetime.now(UTC), {}
    for topic, weight in seasons(folder, (now + search_trend.KST).date()):
        out[topic.name] = hot(topic, weight, "season")
    for name in ("trends.json", "fresh.json"):
        got = read(folder / name)
        for item in got["topics"] if got else ():
            at = item.get("at", got["made"])
            if timedelta(0) <= now - datetime.fromisoformat(at) < KEEP:
                weight = max(0.3, cooled(item["weight"], at, now))
                fits = {key: item[key] for key in Hot._fields}
                new = Hot(**fits | {"words": tuple(item["words"]), "weight": round(weight, 2)})
                if item["name"] not in out or out[item["name"]].weight < new.weight:
                    out[item["name"]] = new
    return list(out.values())


def pick(rng: random.Random, share: tuple[float, float], items: list, mine: list) -> Hot | None:
    pool = mine if mine and rng.random() < 0.8 else items
    if not pool:
        return None
    heat = min(HEAT[1], max(HEAT[0], max(item.weight for item in pool) / 2))
    if rng.random() >= share[0 if mine else 1] * heat:
        return None
    return rng.choices(pool, [item.weight for item in pool])[0]


def mix(visits: list[dict], topics: list[Hot], seed: int, can_write) -> list[dict]:
    """방문의 검색어와 글 소재 일부를 뜨는 주제로 바꾼다. 방문 시각과 횟수는 그대로 둔다.

    can_write(주제, 반말인지)는 그 주제로 지어 둔 글이 있는지다.
    """
    if not topics:
        return visits
    for visit in visits:
        rng = random.Random(f"trend-{seed}-{visit['id']}")
        mine = [item for item in topics if item.interest == visit["interest"]]

        queries = []
        for query in visit["queries"]:
            item = pick(rng, SEARCH, topics, mine)
            queries.append(rng.choice(item.words) if item else query)
        visit["queries"] = queries
        visit["hot"] = sorted({word for item in mine for word in item.words})
        social = visit.get("social")
        if social and social["post"]:
            fits = [item for item in topics if can_write(item.name, social["casual"])]
            item = pick(rng, WRITE, fits, [item for item in fits if item in mine])
            if item:
                social["topic"], social["trend"] = item.name, True
    return visits


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    result = gather()
    print(f"{result['made']} 물어본 곳 {result['asked']}, 실패 {result['failed'] or '없음'}")
    for row in result["topics"]:
        print(f"  {row['name']} ({row['interest']}, {row['source']}, {row['weight']})")
    if "--show" not in sys.argv and len(result["failed"]) < len(result["asked"]):
        write(HERE / "trends.json", result)
