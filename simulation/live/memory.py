"""가상 회원이 자기 이야기와 친한 사람을 기억한다. state/memory에 회원마다 파일 하나를 둔다.

- 이야기: phrases/stories.jsonl에 회원마다 이어지는 글이 순서대로 있다. 다음 편은 하루쯤 지난 뒤에 쓴다.
- 친한 사람: 서로 댓글을 주고받은 가상 회원의 글에 더 자주 반응한다.
- 받은 댓글: 다음 날 읽고 지은 답(phrases/answers.json)이 있으면 그것으로 답한다.

실제 회원의 글과 이름은 남기지 않는다. 이 실행기로 로그인한 적이 있는 핸들만 가상 회원으로 본다.
"""

from __future__ import annotations

import json
import random
import re
import threading
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path

import words

GAP = timedelta(hours=20)  # 같은 이야기의 다음 편까지
WAIT = timedelta(hours=36)  # 이만큼 기다려도 지어 둔 답이 없으면 평소처럼 답한다
KEEP_POSTS, KEEP_COMMENTS = 20, 20
# 아래는 실제 데이터가 쌓이기 전의 가정값이다.
TELL = 0.9  # 글을 쓸 때 이어지는 이야기를 쓰는 비율
LATER = 0.5  # 받은 댓글을 바로 답하지 않고 다음 날로 미루는 비율
CLOSER, CLOSEST = 0.25, 6  # 한 번 주고받을 때마다 반응이 25%씩, 여섯 번까지 늘어난다


class Memory:
    def __init__(self, folder: Path, phrases: Path) -> None:
        self.folder, self.lock = folder, threading.RLock()
        folder.mkdir(parents=True, exist_ok=True)
        self.members: dict[str, dict] = {}
        self.handle_file = folder / "handles.txt"
        known = self.handle_file.read_text(encoding="utf-8") if self.handle_file.exists() else ""
        self.handles = set(known.split())
        self.stories: dict[str, dict[int, list[dict]]] = defaultdict(lambda: defaultdict(list))
        path = phrases / "story-comments.jsonl"  # 글마다 더 지어 둔 댓글
        lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else ()
        more = {item["id"]: item for item in map(json.loads, lines)}
        path = phrases / "stories.jsonl"
        for line in path.read_text(encoding="utf-8").splitlines() if path.exists() else ():
            item = json.loads(line)
            item["hours"] = words.hours_of(f"{item['title']} {item['content']}")
            for tone, texts in item["comments"].items():
                texts += more.get(item["id"], {}).get(tone, [])
            self.stories[item["persona_id"]][item["thread"]].append(item)
            words.BOOK.add_story(item)
        for threads in self.stories.values():
            for steps in threads.values():
                steps.sort(key=lambda item: item["step"])
        path = phrases / "answers.json"
        self.answers = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}

    # ---- 파일 ----

    def of(self, who: str) -> dict:
        with self.lock:
            if who not in self.members:
                path = self.folder / f"{who}.json"
                empty = {"posts": [], "comments": [], "close": {}, "told": {}}
                try:
                    self.members[who] = empty | json.loads(path.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    self.members[who] = empty
            return self.members[who]

    def save(self, who: str) -> None:
        """쓰다가 죽어도 앞의 기억이 남게 새 파일로 바꿔치기한다."""
        path = self.folder / f"{who}.json"
        new = path.with_suffix(".new")
        new.write_text(json.dumps(self.members[who], ensure_ascii=False, indent=1), "utf-8")
        new.replace(path)

    def know(self, handle: str) -> None:
        with self.lock:
            if handle not in self.handles:
                self.handles.add(handle)
                with self.handle_file.open("a", encoding="utf-8", newline="\n") as f:
                    f.write(handle + "\n")

    # ---- 이야기 ----

    def next_story(self, who: str, rng: random.Random, now: datetime, hour: int) -> dict | None:
        """이미 시작한 이야기를 먼저 이어 간다. 앞 편을 건너뛰지 않는다."""
        with self.lock:
            told, going, new = self.of(who)["told"], [], []
            for steps in self.stories.get(who, {}).values():
                left = [item for item in steps if item["id"] not in told]
                if not left or hour not in left[0]["hours"]:
                    continue
                before = [told[item["id"]] for item in steps if item["id"] in told]
                if before and now - datetime.fromisoformat(max(before)) < GAP:
                    continue
                (going if before else new).append(left[0])
        pool = going or new
        return rng.choice(pool) if pool else None

    def wrote(self, who: str, post_id: int, body: dict, now: datetime, story: dict | None) -> None:
        with self.lock:
            own = self.of(who)
            entry = {"id": post_id, "at": now.isoformat(timespec="seconds")}
            entry |= {"title": body["title"], "content": body["content"]}
            if story:
                own["told"][story["id"]] = entry["at"]
                entry["story"] = story["id"]
            own["posts"] = [*own["posts"], entry][-KEEP_POSTS:]
            self.save(who)

    # ---- 사람 ----

    def met(self, who: str, handle: str | None) -> None:
        with self.lock:
            if handle in self.handles:
                close = self.of(who)["close"]
                close[handle] = close.get(handle, 0) + 1
                self.save(who)

    def warmth(self, who: str, handle: str | None) -> float:
        with self.lock:
            return 1 + CLOSER * min(CLOSEST, self.of(who)["close"].get(handle, 0))

    def answer(
        self, who: str, post: dict, comment: dict, rng: random.Random, now: datetime
    ) -> tuple[str | None, bool]:
        """(지어 둔 답, 오늘은 미룰지). 처음 본 가상 회원의 댓글은 기억해 둔다."""
        ready = self.answers.get(str(comment["id"]))
        if ready:
            return ready, False
        handle = (comment.get("author") or {}).get("handle")
        with self.lock:
            if handle not in self.handles:
                return None, False
            own = self.of(who)
            for old in own["comments"]:
                if old["id"] == comment["id"]:
                    late = now - datetime.fromisoformat(old["at"]) > WAIT
                    return None, old["later"] and not late
            entry = {
                "id": comment["id"],
                "at": now.isoformat(timespec="seconds"),
                "from": handle,
                "text": re.sub(r"[\u200b-\u200f\u2060-\u206f]", "", comment["content"] or ""),
                "post": {"title": post["title"], "content": post.get("content") or post["excerpt"]},
                "later": rng.random() < LATER,
            }
            own["comments"] = [*own["comments"], entry][-KEEP_COMMENTS:]
            own["close"][handle] = own["close"].get(handle, 0) + 1
            self.save(who)
            return None, entry["later"]


MEMORY: Memory | None = None
