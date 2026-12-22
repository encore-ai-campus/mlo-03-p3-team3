"""서버에서 실행: curated/ 작성자별 행동 특징 → 유형별 집계(개인 단위 데이터는 서버 밖으로 내보내지 않음).

python features.py /srv/tmi-collector/data/curated > archetype_stats.json
"""

from __future__ import annotations

import json
import re
import sys
from collections import Counter, defaultdict
from datetime import UTC, datetime
from pathlib import Path
from statistics import median

CUR = Path(sys.argv[1])
NOW = datetime(2026, 12, 19, tzinfo=UTC)

# 관심사 사전: 해시태그(정규화)·본문 키워드 → 클러스터
INTERESTS = {
    "ART": [
        "art",
        "illustration",
        "drawing",
        "sketch",
        "painting",
        "artist",
        "digitalart",
        "fanart",
        "oc",
        "aiart",
        "watercolor",
        "그림",
        "일러스트",
        "낙서",
        "드로잉",
        "イラスト",
        "落書き",
        "創作",
        "ファンアート",
    ],
    "PHOTO": [
        "photography",
        "photo",
        "photographer",
        "film",
        "35mm",
        "filmphotography",
        "streetphotography",
        "landscape",
        "사진",
        "필름",
        "写真",
        "フィルム",
        "風景",
    ],
    "PET": [
        "cat",
        "cats",
        "dog",
        "dogs",
        "caturday",
        "pet",
        "kitten",
        "puppy",
        "catsofbluesky",
        "dogsofbluesky",
        "고양이",
        "강아지",
        "냥",
        "댕댕",
        "반려",
        "猫",
        "ねこ",
        "いぬ",
        "愛犬",
    ],
    "NATURE": [
        "birds",
        "bird",
        "birding",
        "nature",
        "wildlife",
        "flowers",
        "hiking",
        "sky",
        "sunset",
        "insects",
        "새",
        "꽃",
        "하늘",
        "노을",
        "野鳥",
        "夕焼け",
    ],
    "PLANT": [
        "plants",
        "garden",
        "gardening",
        "houseplants",
        "식물",
        "화분",
        "가드닝",
        "植物",
        "園芸",
    ],
    "BOOK": [
        "books",
        "booksky",
        "reading",
        "bookstodon",
        "amreading",
        "novel",
        "poetry",
        "writing",
        "writer",
        "책",
        "독서",
        "소설",
        "시집",
        "読書",
        "小説",
    ],
    "MUSIC": [
        "music",
        "vinyl",
        "nowplaying",
        "album",
        "concert",
        "band",
        "song",
        "listening",
        "음악",
        "노래",
        "앨범",
        "공연",
        "音楽",
        "ライブ",
        "曲",
    ],
    "FILM": [
        "movie",
        "movies",
        "film",
        "letterboxd",
        "letterboxdfriday",
        "lastfourwatched",
        "tv",
        "anime",
        "drama",
        "영화",
        "드라마",
        "애니",
        "映画",
        "アニメ",
        "ドラマ",
    ],
    "GAME": [
        "gamedev",
        "indiedev",
        "indiegame",
        "gaming",
        "videogames",
        "game",
        "nintendo",
        "pixelart",
        "screenshotsaturday",
        "게임",
        "ゲーム",
    ],
    "FOOD": [
        "food",
        "cooking",
        "recipe",
        "baking",
        "dinner",
        "lunch",
        "breakfast",
        "foodie",
        "요리",
        "집밥",
        "먹스타",
        "맛집",
        "빵",
        "料理",
        "ごはん",
        "飯",
    ],
    "CAFE": ["coffee", "cafe", "tea", "latte", "커피", "카페", "홈카페", "コーヒー", "カフェ"],
    "CRAFT": [
        "crafts",
        "knitting",
        "crochet",
        "pottery",
        "ceramics",
        "sewing",
        "embroidery",
        "handmade",
        "diy",
        "뜨개",
        "도자기",
        "공예",
        "編み物",
        "陶芸",
        "手芸",
    ],
    "FITNESS": [
        "running",
        "run",
        "cycling",
        "bike",
        "fitness",
        "workout",
        "gym",
        "swim",
        "marathon",
        "러닝",
        "달리기",
        "자전거",
        "운동",
        "헬스",
        "ランニング",
        "自転車",
        "筋トレ",
    ],
    "TECH": [
        "tech",
        "programming",
        "coding",
        "linux",
        "opensource",
        "python",
        "dev",
        "ai",
        "3dprinting",
        "개발",
        "코딩",
        "プログラミング",
    ],
    "TRAVEL": ["travel", "trip", "japan", "korea", "city", "여행", "旅行", "旅"],
    "SPORTS": [
        "football",
        "soccer",
        "nba",
        "baseball",
        "nfl",
        "hockey",
        "f1",
        "야구",
        "축구",
        "농구",
        "野球",
        "サッカー",
    ],
    "FASHION": ["fashion", "ootd", "outfit", "makeup", "nails", "패션", "코디", "ファッション"],
    "HOLIDAY": ["christmas", "xmas", "holiday", "크리스마스", "クリスマス"],
}
WORD = {}
for k, words in INTERESTS.items():
    for w in words:
        WORD.setdefault(w.lower(), k)
ASCII_WORD = re.compile(r"[a-z0-9]+")
EMOJI = re.compile("[\U0001f300-\U0001faff\u2600-\u27bf]")
LAUGH = re.compile(r"ㅋㅋ|ㅎㅎ|\blol\b|\blmao\b|\bhaha|w{3,}|草|笑")
KO_POLITE = re.compile(r"(요|니다|세요|어요|아요|죠)[.!?~ ]*$|(요|니다)[.!?~]")
KO_CASUAL = re.compile(r"(다|야|지|네|음|함|임|ㅋ)[.!?~ ]*$")


def interests_of(text: str, tags: list[str]) -> Counter:
    c = Counter()
    for t in tags:
        t = t.lower()
        if t in WORD:
            c[WORD[t]] += 2
    low = text.lower()
    for w in ASCII_WORD.findall(low):
        if w in WORD:
            c[WORD[w]] += 1
    tokens = re.findall(r"[가-힣]+|[^\sA-Za-z0-9가-힣]+", text)
    for w, k in WORD.items():
        if w.isascii():
            continue
        if len(w) >= 2:
            if w in text:
                c[k] += 1
        else:
            # 한 글자 단어(시·새·책·猫·本…)는 '다시', '새로', '책임', '日本' 같은 오탐이 많아 단독 토큰(+조사)만 인정
            if any(
                tok == w or (re.fullmatch(w + r"(은|는|이|가|을|를|도|에|의|랑|과|와)", tok))
                for tok in tokens
            ):
                c[k] += 1
    return c


def tier(v: float, cuts: list[tuple[float, str]]) -> str:
    for cut, name in cuts:
        if v < cut:
            return name
    return cuts[-1][1]


posts = [json.loads(line) for line in (CUR / "posts.jsonl").open(encoding="utf-8")]
prof = {}
for line in (CUR / "profiles.jsonl").open(encoding="utf-8"):
    d = json.loads(line)
    prof[d["author"]] = d
media = defaultdict(list)
for line in (CUR / "media_assets.jsonl").open(encoding="utf-8"):
    m = json.loads(line)
    media[m["post_key"]].append(m["kind"])
liked = Counter(json.loads(line)["liker"] for line in (CUR / "likes.jsonl").open(encoding="utf-8"))

by_author = defaultdict(list)
for p in posts:
    by_author[p["author"]].append(p)

authors = []
for a, ps in by_author.items():
    pr = prof.get(a, {})
    texts = [p.get("text") or "" for p in ps]
    n = len(ps)
    lang = Counter((p.get("langs") or ["?"])[0] for p in ps).most_common(1)[0][0]
    kinds = [k for p in ps for k in media.get(p["post_key"], [])]
    img_posts = sum(1 for p in ps if media.get(p["post_key"]))
    inter = Counter()
    for p, t in zip(ps, texts, strict=True):
        inter += interests_of(t, p.get("hashtags") or [])
    inter += interests_of(pr.get("description") or "", [])
    try:
        age = max(
            (NOW - datetime.fromisoformat(pr["account_created_at"].replace("Z", "+00:00"))).days, 1
        )
    except Exception:
        age = None
    rate = (pr.get("posts_count") or 0) / age if age else None
    ko_end = [t for t in texts if lang == "ko" and t.strip()]
    authors.append(
        {
            "lang": lang,
            "n": n,
            "rate": rate,
            "followers": pr.get("followers_count") or 0,
            "follows": pr.get("follows_count") or 0,
            "age_days": age,
            "media_ratio": img_posts / n,
            "images_per_post": (len(kinds) / img_posts) if img_posts else 0,
            "video_ratio": (kinds.count("video") / len(kinds)) if kinds else 0,
            "text_len": median(len(t) for t in texts),
            "emoji": sum(bool(EMOJI.search(t)) for t in texts) / n,
            "laugh": sum(bool(LAUGH.search(t.lower())) for t in texts) / n,
            "question": sum("?" in t or "？" in t for t in texts) / n,
            "exclaim": sum("!" in t or "！" in t for t in texts) / n,
            "hashtags": sum(len(p.get("hashtags") or []) for p in ps) / n,
            "reply_ratio": sum(1 for p in ps if p.get("reply_to")) / n,
            "likes_given": liked.get(a, 0),
            "ko_polite": (sum(bool(KO_POLITE.search(t)) for t in ko_end) / len(ko_end))
            if ko_end
            else None,
            "ko_casual": (sum(bool(KO_CASUAL.search(t)) for t in ko_end) / len(ko_end))
            if ko_end
            else None,
            "interests": [k for k, _ in inter.most_common(2)],
            "has_bio": bool((pr.get("description") or "").strip()),
        }
    )


def activity_type(x: dict) -> str:
    if x["interests"] and x["interests"][0] == "PET" and x["media_ratio"] >= 0.5:
        return "PET_DIARY"
    if x["reply_ratio"] >= 0.5:
        return "TALKER"
    if x["rate"] is not None and x["rate"] < 0.5 and x["images_per_post"] >= 2:
        return "WEEKENDER"
    if x["text_len"] >= 180 or (x["rate"] is not None and x["rate"] < 0.3):
        return "CURATOR"
    if x["media_ratio"] >= 0.8 and x["text_len"] < 80:
        return "RECORDER"
    return "DAILY"


def tone(x: dict) -> str:
    if x["laugh"] >= 0.3:
        return "T08"  # 농담형
    if x["emoji"] >= 0.4:
        return "T04"  # 이모지형
    if x["question"] >= 0.4:
        return "T06" if x["exclaim"] >= 0.3 else "T03"
    if x["text_len"] >= 180:
        return "T02"  # 묘사형(긴 글)
    if x["text_len"] < 25:
        return "T10"  # 짧은 관찰형
    if x["emoji"] < 0.05 and x["exclaim"] < 0.1:
        return "T05"  # 담백형
    return "T07"  # 일기형


FREQ = [(0.5, "light"), (3, "regular"), (15, "heavy"), (1e9, "power")]
FOL = [(100, "nano"), (1000, "micro"), (10000, "mid"), (1e12, "large")]

for x in authors:
    x["type"] = activity_type(x)
    x["tone"] = tone(x)
    x["freq"] = tier(x["rate"], FREQ) if x["rate"] is not None else "unknown"
    x["fol"] = tier(x["followers"], FOL)
    x["main_interest"] = x["interests"][0] if x["interests"] else "DAILY_LIFE"
    x["sub_interest"] = x["interests"][1] if len(x["interests"]) > 1 else None


def summarize(group: list[dict]) -> dict:
    def q(key):
        v = sorted(g[key] for g in group if g[key] is not None)
        return (
            {
                "p25": round(v[len(v) // 4], 3),
                "p50": round(v[len(v) // 2], 3),
                "p75": round(v[3 * len(v) // 4], 3),
                "mean": round(sum(v) / len(v), 3),
            }
            if v
            else None
        )

    return {
        "n": len(group),
        **{
            k: q(k)
            for k in (
                "rate",
                "media_ratio",
                "images_per_post",
                "video_ratio",
                "text_len",
                "emoji",
                "laugh",
                "question",
                "hashtags",
                "reply_ratio",
                "followers",
                "follows",
            )
        },
        "tone": dict(Counter(g["tone"] for g in group).most_common()),
        "freq": dict(Counter(g["freq"] for g in group).most_common()),
        "fol": dict(Counter(g["fol"] for g in group).most_common()),
        "main_interest": dict(Counter(g["main_interest"] for g in group).most_common()),
        "pair": [
            f"{a}+{b}"
            for (a, b), _ in Counter(
                (g["main_interest"], g["sub_interest"]) for g in group if g["sub_interest"]
            ).most_common(10)
        ],
    }


out = {
    "authors": len(authors),
    "lang": dict(Counter(x["lang"] for x in authors).most_common(5)),
    "overall": summarize(authors),
    "by_type": {
        t: summarize([x for x in authors if x["type"] == t])
        for t in ["RECORDER", "DAILY", "WEEKENDER", "CURATOR", "TALKER", "PET_DIARY"]
    },
    "ko": summarize([x for x in authors if x["lang"] == "ko"]),
    "ko_formality": {
        "polite_p50": median(
            [x["ko_polite"] for x in authors if x["ko_polite"] is not None] or [0]
        ),
        "mostly_polite": sum(1 for x in authors if (x["ko_polite"] or 0) >= 0.5),
        "mostly_casual": sum(
            1 for x in authors if (x["ko_casual"] or 0) >= 0.5 and (x["ko_polite"] or 0) < 0.5
        ),
        "ko_authors": sum(1 for x in authors if x["lang"] == "ko"),
    },
    "ko_type": dict(Counter(x["type"] for x in authors if x["lang"] == "ko").most_common()),
    "type_interest": {
        t: dict(Counter(x["main_interest"] for x in authors if x["type"] == t).most_common(8))
        for t in ["RECORDER", "DAILY", "WEEKENDER", "CURATOR", "TALKER", "PET_DIARY"]
    },
    "note": "post times reflect collection window (KST 19-03, Fri/Sat), not user habits",
}
print(json.dumps(out, ensure_ascii=False, indent=1))
