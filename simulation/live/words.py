"""가상 회원이 쓰는 글과 댓글. 모두 새로 지은 문장이며 실제 이용자의 글이 아니다.

phrases 폴더에 posts, comments, replies, chats(.jsonl)가 있으면 그것을 쓰고, 맞는 것이 없으면 아래 문장을 쓴다.
trend(뜨는 주제), season(때마다 도는 주제), fresh(새로 뜬 검색어), ads(광고)는 줄마다 kind가 있다.
"""

import json
import random
import re
import threading
from collections import Counter, defaultdict
from pathlib import Path

OPENERS = (
    "오늘은 {x}",
    "{x} 기록",
    "{x} 이야기",
    "요즘 빠진 {x}",
    "{x} 남겨 두기",
    "주말의 {x}",
    "{x}, 생각보다 좋았다",
)
POLITE = (
    "오늘 {x} 이야기를 조금 남겨 봐요.", "생각보다 시간이 빨리 갔어요.", "다음에는 조금 더 일찍 나서려고요.",
    "조금 피곤했지만 기분은 좋았어요.", "비슷한 거 좋아하시는 분 있나요?", "추천할 만한 곳이 있으면 알려 주세요.",
    "별일 없는 하루였는데 이런 게 오래 기억나더라고요.", "처음 해 봤는데 어렵지 않았어요.", "내일도 이어서 적어 볼게요.",
)  # fmt: skip
CASUAL = (
    "오늘 {x} 얘기 조금만.", "생각보다 시간 순삭.", "다음엔 좀 더 일찍 나가야지.", "좀 피곤한데 그래도 기분은 좋았다.",
    "이런 거 좋아하는 사람?", "추천할 데 있으면 알려 줘.", "별일 없는 하루인데 이런 게 오래 남더라.",
    "처음 해 봤는데 할 만하다.", "내일 이어서 써야지.",
)  # fmt: skip
COMMENTS = (
    "오 이거 좋네요", "저도 비슷했어요", "분위기 좋다", "덕분에 웃고 가요", "여기 어디예요?", "다음에 저도 해 볼래요",
    "공감합니다", "기록해 두셔서 좋네요", "와 부럽다", "오늘 하루도 고생하셨어요", "이거 보니까 저도 하고 싶어지네요", "자세히 알려 주실 수 있나요?",
)  # fmt: skip
REPLIES = (
    "저도 그렇게 생각해요", "맞아요 ㅋㅋ", "오 그건 몰랐네요", "혹시 어떻게 하셨어요?", "저는 조금 달랐어요", "좋은 정보 감사해요",
    "ㅋㅋㅋ 인정", "다음에 후기 남겨 주세요",
)  # fmt: skip
THANKS = (
    "고마워요!",
    "봐 주셔서 감사해요",
    "다음에 또 올릴게요",
    "그쵸 ㅎㅎ",
    "궁금한 거 있으면 물어보세요",
    "저도 반가워요",
)


def post(rng: random.Random, topic: str, casual: bool, tags: list[str]) -> dict:
    lines = rng.sample(CASUAL if casual else POLITE, rng.choice((1, 2, 2, 3, 4)))
    out = {
        "title": rng.choice(OPENERS).format(x=topic)[:100],
        "content": " ".join(lines).format(x=topic),
        "tags": tags[:3],
    }
    if rng.random() < 0.4:
        out["background_color"] = rng.choice(
            ("#fde2e4", "#e2ece9", "#dfe7fd", "#fff1e6", "#2b2d42")
        )
    return out


# 문장에 나온 말로 어울리는 시간(KST)을 짐작한다. 여러 개가 걸리면 모두 맞는 시간, 없으면 아무 때나.
HOURS = (
    (re.compile(r"점심|맛점"), range(11, 15)),
    (re.compile(r"퇴근|노을|저녁|야근"), range(17, 23)),
    (re.compile(r"출근|아침|모닝|등교"), range(6, 11)),
    (re.compile(r"해돋이|일출"), range(6, 12)),
    (re.compile(r"새벽|한밤|잠이 안|자야|잘 준비|하루 끝|하루의 끝"), (22, 23, 0, 1, 2, 3, 4)),
)

SLACK = 3  # 글에 맞는 말을 아무 글에나 쓰는 말보다 이만큼 더 써도 된다
ANYTIME = ("오늘 들은 말", "주말 계획")  # 자기 소재가 지금 시각과 맞지 않을 때 대신 쓰는 소재


def hours_of(text: str) -> set[int]:
    """'어제', '내일'이 붙은 때는 지금 시각을 말하는 것이 아니라서 뺀다."""
    text = re.sub(r"(어제|내일|매일|그날)\s*\S+|밤새\S*|밤샘", " ", text)
    fits = [set(hours) for word, hours in HOURS if word.search(text)]
    both = set.intersection(*fits) if fits else set(range(24))
    return both or set.union(*fits)


STORY, THEME = "story:", "theme:"
END = re.compile(r"[\s.!?~,ㅋㅎ]+")
SAD = THEME + "힘듦"  # 힘든 글에는 다른 이야깃거리가 있어도 이 말을 먼저 한다


def bare(text: str) -> str:
    """끝맺음만 다른 같은 말을 알아보게 한다."""
    return END.sub("", text)


def vary(rng: random.Random, text: str) -> str:
    """같은 말이라도 사람마다 다르게 끝맺는다. 뜻은 바꾸지 않는다."""
    if laugh := re.search(r"[ㅋㅎ]{2,}", text):
        return text.replace(laugh[0], rng.choice(("ㅋㅋ", "ㅋㅋㅋ", "ㅎㅎ")), 1)
    plain = text.rstrip(".~!")
    return plain + rng.choice(("", ".", "!", "~")) if re.search(r"[가-힣]$", plain) else text


class Book:
    """만들어 둔 문장. 가장 적게 쓴 것부터 골라 같은 문장이 되풀이되는 것을 늦춘다.

    used에 쓴 번호를 적어 두어 다시 켜도 이어진다.
    """

    def __init__(self, folder: Path | None = None, used: Path | None = None) -> None:
        self.pools: dict[tuple, list[dict]] = defaultdict(list)
        self.topics: dict[str, str] = {}  # 글 본문 -> 소재. 가상 회원의 글에 어울리는 댓글을 고른다
        self.used, self.lock, self.count = used, threading.Lock(), Counter()
        self.rewrites: dict[str, list[str]] = defaultdict(list)  # 검색어 -> 바꿔 찾을 말
        path = folder and folder / "search-rewrites.jsonl"
        for line in path.read_text(encoding="utf-8").splitlines() if path and path.exists() else ():
            pair = json.loads(line)
            self.rewrites[pair["from"]].append(pair["to"])
        self.own: dict[str, str] = {}  # 글 본문 -> 그 글에만 맞는 말을 모은 곳
        path = folder and folder / "story-comments.jsonl"  # 글마다 더 지어 둔 댓글과 답글
        lines = path.read_text(encoding="utf-8").splitlines() if path and path.exists() else ()
        self.more = {item["id"]: item for item in map(json.loads, lines)}
        self.themes: dict[str, list[str]] = {}  # 이야깃거리 -> 글에서 찾을 말
        path = folder and folder / "themes.json"
        for name, theme in (
            json.loads(path.read_text("utf-8")).items() if path and path.exists() else ()
        ):
            self.themes[THEME + name] = theme["words"]
            for casual, key in ((True, "casual"), (False, "polite")):
                for n, text in enumerate(theme[key]):
                    item = {"id": f"{THEME}{name}-{key}-{n}", "content": text}
                    self.pools["comment", THEME + name, casual].append(
                        item | {"hours": hours_of(text)}
                    )
        for name in ("posts", "comments", "replies", "chats", "trend", "season", "fresh", "ads"):
            path = folder and folder / f"{name}.jsonl"
            if not path or not path.exists():
                continue
            for line in path.read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                item = json.loads(line)
                said = [item.get("title", ""), item.get("content", "")]
                said += [each["text"] for each in item.get("lines", [])]
                kind = item.get("kind") or name[:-1]
                if kind in ("post", "chat"):
                    said.append(item["topic"] or "")
                item["hours"] = hours_of(" ".join(said))
                if kind == "post":
                    self.topics[item["content"]] = item["topic"]
                    if item.get("id") in self.more:
                        self.add_story(item | {"comments": {"casual": [], "polite": []}})
                if kind == "ad":  # 광고 문구 -> 업종. 가상 광고주의 광고에 어울리는 댓글을 고른다
                    self.topics[item["body"]] = item["topic"]
                self.pools[kind, item.get("topic"), item["casual"]].append(item)
                if kind == "chat":
                    self.pools["people", item["people"]].append(item)
                    self.pools["people", item["people"], item["casual"]].append(item)
        if used and used.exists():
            self.count.update(used.read_text(encoding="utf-8").split())

    def pick(
        self, rng: random.Random, *key, hour: int | None = None, fresh: bool = False
    ) -> dict | None:
        """fresh면 한 번도 쓰지 않은 것만. hour에 어울리는 것이 없으면 None. 때가 맞지 않는 말을 하느니 다른 문장을 쓴다."""
        with self.lock:
            pool = [i for i in self.pools.get(key, ()) if hour is None or hour in i["hours"]]
            if not pool:
                return None
            least = min(self.count[item["id"]] for item in pool)
            if fresh and least:
                return None
            item = rng.choice([item for item in pool if self.count[item["id"]] == least])
            self.count[item["id"]] += 1
            if self.used:
                with self.used.open("a", encoding="utf-8") as f:
                    f.write(item["id"] + "\n")
            return item

    def worn(self, *key, hour: int | None = None) -> tuple[int, int] | None:
        """이 시각에 맞는 문장을 (같은 묶음의 다른 문장보다 더 쓴 횟수, 쓴 횟수). 맞는 것이 없으면 None."""
        pool = self.pools.get(key, ())
        fits = [self.count[i["id"]] for i in pool if hour is None or hour in i["hours"]]
        return (min(fits) - min(self.count[i["id"]] for i in pool), min(fits)) if fits else None

    def post(
        self, rng: random.Random, topic: str, casual: bool, tags: list[str], hour: int | None = None
    ) -> dict | None:
        """문장 파일이 있는데 이 시각에 맞는 글이 없으면 None. 그때는 글을 쓰지 않는다."""
        out = post(rng, topic, casual, tags)
        if ("post", topic, casual) not in self.pools:
            return out
        # 이 시각에 맞는 글이 한두 개뿐이면 그것만 되풀이된다. 그럴 때는 덜 쓴 다른 소재로 넘어간다.
        names = (topic, *rng.sample(ANYTIME, len(ANYTIME)))
        worn = {name: self.worn("post", name, casual, hour=hour) for name in names}
        names = [name for name in names if worn[name]]
        fresh = [name for name in names if worn[name][0] <= 0]
        name = fresh[0] if fresh else min(names, key=lambda n: worn[n][1], default=None)
        item = name and self.pick(rng, "post", name, casual, hour=hour)
        return item and out | {k: item[k] for k in ("title", "content", "tags")}

    def comment(
        self, rng: random.Random, casual: bool, content: str, hour: int | None = None
    ) -> str:
        own = self.own.get(content)
        if own and (self.worn("comment", own, casual) or (0, 1))[1] == 0:
            # 이 글에만 맞는 말은 한 번만 쓴다. 지금 시각과 맞지 않으면 다음 사람이 쓰게 둔다.
            if item := self.pick(rng, "comment", own, casual, hour=hour, fresh=True):
                return vary(rng, item["content"])
        topic = self.topics.get(content)
        names = [topic, *self.about(content)] if topic else self.about(content)
        # 글에 맞는 말도 아무 글에나 쓰는 말보다 많이 썼으면 그만 쓴다.
        worn = {name: self.worn("comment", name, casual, hour=hour) for name in (*names, None)}
        limit = worn[None][1] + SLACK if worn[None] else float("inf")
        fits = [name for name in names if worn[name] and worn[name][1] <= limit]
        name = fits[0] if topic in fits else min(fits, key=lambda n: worn[n][1], default=None)
        item = self.pick(rng, "comment", name, casual, hour=hour)
        return vary(rng, item["content"]) if item else rng.choice(COMMENTS)

    def about(self, content: str) -> list[str]:
        """글에 나온 이야깃거리. 힘든 이야기가 있으면 그것만 본다."""
        text = f" {content}"
        found = [name for name, said in self.themes.items() if any(word in text for word in said)]
        return [SAD] if SAD in found else found

    def add_story(self, story: dict) -> None:
        """이어지는 이야기의 한 편과, 그 글을 읽은 사람이 할 만한 말."""
        topic = self.own[story["content"]] = f"{STORY}{story['id']}"
        more = self.more.get(story["id"], {})
        for casual, key in ((True, "casual"), (False, "polite")):
            for n, text in enumerate(story["comments"][key] + more.get(key, [])):
                item = {"id": f"{topic}-{key}-{n}", "content": text, "hours": hours_of(text)}
                self.pools["comment", topic, casual].append(item)
        for n, row in enumerate(more.get("replies", ())):
            item = {
                "id": f"{topic}-reply-{n}",
                "content": row["text"],
                "hours": hours_of(row["text"]),
            }
            self.pools["answer", topic, bare(row["to"]), row["casual"]].append(item)

    def answer(
        self, rng: random.Random, casual: bool, content: str, comments: list[dict], hour: int | None
    ) -> tuple[dict, str] | None:
        """(댓글, 그 댓글에 맞게 지어 둔 답글). 아직 쓰지 않은 것이 없으면 None."""
        if own := self.own.get(content):
            for comment in rng.sample(comments, len(comments)):
                key = ("answer", own, bare(comment["content"]), casual)
                if item := self.pick(rng, *key, hour=hour, fresh=True):
                    return comment, vary(rng, item["content"])
        return None

    def rewrite(self, rng: random.Random, query: str) -> str | None:
        """앞에 있는 말을 더 자주 고른다. 같은 쌍을 여러 사람이 써야 집계에 남는다."""
        pool = self.rewrites.get(query)
        return pool[min(len(pool) - 1, int(rng.expovariate(0.9)))] if pool else None

    def has(self, topic: str, casual: bool) -> bool:
        """몇 개 없으면 같은 글이 되풀이되므로 없는 것으로 본다."""
        return len(self.pools.get(("post", topic, casual), ())) >= 3

    def ad(self, rng: random.Random, trade: str) -> dict | None:
        """광고주가 올릴 글과 광고 문구. 광고는 존댓말로만 쓴다."""
        return self.pick(rng, "ad", trade, False)

    def ad_comment(
        self, rng: random.Random, casual: bool, body: str, hour: int | None = None
    ) -> str | None:
        """광고에 다는 말. 지어 둔 것이 없으면 None. 일상 글에 다는 말은 광고에 어울리지 않는다."""
        topic = self.topics.get(body)
        item = topic and self.pick(rng, "ad_comment", topic, casual, hour=hour)
        item = item or self.pick(rng, "ad_comment", None, casual, hour=hour)
        return item and item["content"]

    def reply(self, rng: random.Random, casual: bool, hour: int | None = None) -> str:
        item = self.pick(rng, "reply", None, casual, hour=hour)
        return vary(rng, item["content"]) if item else rng.choice(REPLIES)

    def thanks(self, rng: random.Random, casual: bool, hour: int | None = None) -> str:
        item = self.pick(rng, "thanks", None, casual, hour=hour)
        return vary(rng, item["content"]) if item else rng.choice(THANKS)

    def chat(
        self, rng: random.Random, size: int, hour: int | None = None, casual: bool | None = None
    ) -> dict | None:
        """size명 안에서 할 수 있는 대화 하나. 한 방의 말투는 늘 같다."""
        tone = () if casual is None else (casual,)
        sizes = [
            key[1]
            for key, pool in self.pools.items()
            if key[0] == "people"
            and key[2:] == tone
            and key[1] <= size
            and any(hour is None or hour in item["hours"] for item in pool)
        ]
        if size > 2:
            sizes = [n for n in sizes if n > 2] or sizes
        return (
            self.pick(rng, "people", rng.choice(sorted(sizes)), *tone, hour=hour) if sizes else None
        )


BOOK = Book()
