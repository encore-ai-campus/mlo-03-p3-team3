"""신고받을 만한 글을 가상 회원이 올리고, 다른 가상 회원이 그것만 신고한다. 판정은 사람이 관리자 화면에서 한다.

config.json의 reports에 시작하는 날(from)과 하루 건수(a_day)를 적을 때만 움직인다. 글은 phrases/cases.jsonl에 있다.
이 실행기가 올린 글의 번호(state/cases.json)만 신고하므로 실제 회원의 글은 신고되지 않는다.
**올린 글은 실제 회원에게도 보인다.** 켜기 전에 팀에 알리고 판정할 사람을 정한다.
"""

from __future__ import annotations

import json
import random
import threading
from datetime import date
from pathlib import Path

COMPANY = 1_000_000  # 이 번호부터는 회사 계정이라 올리지도 신고하지도 않는다
LATER = 3600  # 초. 글이 올라가고 이만큼 지난 뒤에 신고한다
# 아래는 모두 가정값이다.
REPORTERS = (1, 4)  # 글 하나를 신고하는 사람 수
REASONS = ("spam", "abuse", "privacy", "etc")


def load(folder: Path, conf: dict) -> list[dict]:
    """설치할 때마다 바뀌는 코드 폴더 밖에 글을 두려면 reports에 file을 적는다."""
    named = conf.get("file")
    path = Path(named).expanduser() if named else folder / "cases.jsonl"
    if not path.exists():
        if named:
            raise SystemExit(f"신고할 글 파일이 없습니다: {named}")
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def add(visits: list[dict], day: date, conf: dict, seed: int, folder: Path) -> None:
    """글을 올릴 방문에 case를, 신고할 방문에 reports를 붙인다. 한 글은 한 번만 쓴다."""
    turn = (day - date.fromisoformat(conf["from"])).days
    if turn < 0:
        return
    todays = load(folder, conf)[turn * conf["a_day"] : (turn + 1) * conf["a_day"]]
    people = [v for v in visits if v.get("social") and v["account"] < COMPANY and not v["join"]]
    rng = random.Random(f"{seed}-cases-{day}")
    # 신고할 사람이 뒤에 남도록 하루의 앞쪽 방문에서 고른다.
    writers = people[: len(people) * 2 // 3]
    rng.shuffle(writers)
    for case, writer in zip(todays, writers, strict=False):
        writer["case"] = case
        after = [
            v
            for v in people
            if v["start"] >= writer["start"] + LATER and v["account"] != writer["account"]
        ]
        one_each = list({v["account"]: v for v in after}.values())
        for visit in rng.sample(one_each, min(len(one_each), rng.randint(*REPORTERS))):
            sure = case["intended"] in REASONS and rng.random() < conf.get("right", 1)
            reason = case["intended"] if sure else rng.choice(REASONS)
            visit.setdefault("reports", []).append({"case": case["id"], "reason": reason})


class Posted:
    """올린 글의 번호. 다시 켜도 이어진다."""

    def __init__(self, path: Path) -> None:
        self.path, self.lock = path, threading.Lock()
        path.parent.mkdir(parents=True, exist_ok=True)
        self.ids = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}

    def add(self, case: str, post_id: int) -> None:
        with self.lock:
            self.ids[case] = post_id
            fresh = self.path.with_suffix(".new")
            fresh.write_text(json.dumps(self.ids), encoding="utf-8")
            fresh.replace(self.path)


POSTED: Posted | None = None
