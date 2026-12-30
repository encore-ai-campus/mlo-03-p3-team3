"""정한 회원 묶음은 정한 날에만 오고, 그날의 활동량도 정한 대로 한다(요청서 5).

    "groups": {"from": "2027-01-01", "first": 600, "sizes": {"regular": 20, "heavy": 15}}

first번 회원부터 sizes에 적은 순서대로 나눈다. 누가 언제 쉬는지는 TABLE이 정하고 무작위로 정하지 않는다.
묶음이 아닌 회원의 방문 계획은 이 기능을 켜기 전과 같다. 묶음의 회원은 톡방에 넣지 않는다.
"""

from __future__ import annotations

import json
import random
from collections import Counter, defaultdict
from datetime import date, datetime

import scenario
from scenario import plan_day

AWAY, LEAST, LESS, USUAL, ACTIVE = "away", "least", "less", "usual", "active"
# 이름: (화면에 보일 이름, 첫날부터의 활동). 표보다 뒤의 날은 마지막 날과 같다.
TABLE = {
    "regular": ("일반", (USUAL,)),
    "heavy": ("헤비", (ACTIVE,)),
    "fading": ("활동 감소", (ACTIVE, USUAL, LESS, LEAST)),
    "stopped": ("활동 중단", (USUAL, USUAL, AWAY)),
    "returning": ("복귀", (USUAL, AWAY, AWAY, USUAL)),
    "unanswered": ("받은 반응이 적음", (USUAL,)),
}
# 아래는 가정값이다.
ACTIVE_VISITS, ACTIVE_VIEWS = 5, 1.3
LESS_VISITS, LESS_VIEWS = 1, 0.5
DAY = (8 * 60, 23 * 60 + 30)  # 활발한 날에 더하는 방문의 시간


def people(conf: dict) -> dict[int, str]:
    """회원 번호 → 묶음."""
    if wrong := conf["sizes"].keys() - TABLE.keys():
        raise SystemExit(f"groups에 모르는 묶음이 있습니다: {', '.join(sorted(wrong))}")
    out, at = {}, conf["first"]
    for name, size in conf["sizes"].items():
        out |= dict.fromkeys(range(at, at + size), name)
        at += size
    return out


def started(conf: dict | None, day: date) -> bool:
    return bool(conf) and day >= date.fromisoformat(conf["from"])


def level(conf: dict, name: str, day: date) -> str | None:
    """그날의 활동. 시작하기 전이면 None이고 다른 회원과 똑같이 다닌다."""
    turn = (day - date.fromisoformat(conf["from"])).days
    table = TABLE[name][1]
    return table[min(turn, len(table) - 1)] if turn >= 0 else None


def apply(
    visits: list[dict],
    personas: list[dict],
    conf: dict,
    day: date,
    holidays: set[date],
    config: dict,
) -> list[dict]:
    """묶음 회원의 방문만 표대로 다시 짠다. personas는 오늘까지 가입하는 회원이다."""
    who = people(conf)
    if not started(conf, day):
        return visits
    if max(who) >= len(personas):
        raise SystemExit(f"groups는 회원이 {max(who) + 1}명 이상일 때 쓸 수 있습니다.")
    if not config.get("social"):
        raise SystemExit("groups는 글과 댓글을 쓰는 social을 켜야 쓸 수 있습니다.")
    joining = {visit["account"] for visit in visits if visit["join"]}
    out = [visit for visit in visits if visit["account"] not in who]
    for account, name in who.items():
        now = level(conf, name, day)
        if now == AWAY:
            continue
        # joined를 0으로 두면 쉬는 날이거나 결석할 날이어도 온다.
        mine = scenario.plan(
            [personas[account]], day, holidays, config["seed"], 0, 0, config["social"]
        )
        rng = random.Random(f"group-{config['seed']}-{day}-{personas[account]['persona_id']}")
        mine = shape(mine, now, rng, day)
        for n, visit in enumerate(mine):
            visit |= {"account": account, "join": account in joining and n == 0, "group": name}
        if name == "unanswered":
            mine[0]["social"]["post"] = True
        out += mine
    quiet = [personas[n]["핸들"] for n, name in who.items() if name == "unanswered"]
    for visit in out:
        visit["quiet"] = quiet
    return sorted(out, key=lambda visit: (visit["start"], visit["id"]))


def shape(mine: list[dict], now: str, rng: random.Random, day: date) -> list[dict]:
    if now == ACTIVE:
        midnight = datetime(day.year, day.month, day.day, tzinfo=plan_day.KST).timestamp()
        while len(mine) < ACTIVE_VISITS:
            start = midnight + rng.randint(*DAY) * 60
            if all(abs(start - v["start"]) >= scenario.VISIT_GAP * 60 for v in mine):
                more = json.loads(json.dumps(mine[0])) | {"start": start, "queries": []}
                more["social"]["post"] = False
                mine.append(more)
    elif now == LESS:
        mine = mine[:LESS_VISITS]
    elif now == LEAST:
        mine = mine[:1]
    mine.sort(key=lambda visit: visit["start"])
    for n, visit in enumerate(mine, 1):
        visit["id"] = f"{visit['id'].rsplit('-', 1)[0]}-{n}"
        if now == ACTIVE:
            visit["views"] = round(visit["views"] * ACTIVE_VIEWS)
        elif now == LESS:
            visit["views"] = max(scenario.MIN_VIEWS, round(visit["views"] * LESS_VIEWS))
        elif now == LEAST:
            visit |= {"views": scenario.MIN_VIEWS, "queries": []}
            visit["social"] |= {"comments": 0, "post": False, "answer": 0}
    return mine


def rows(personas: list[dict], conf: dict, day: date) -> list[tuple]:
    """배정표. 회원 번호가 들어 있어 실행한 컴퓨터에만 둔다."""
    return [
        (n, personas[n]["persona_id"], personas[n]["핸들"], name, level(conf, name, day))
        for n, name in people(conf).items()
        if level(conf, name, day)
    ]


def summary(assigned: list[list[str]], visits: list[list[str]], said: list[list[str]]) -> list[str]:
    """묶음별 대상과 실제로 온 사람. 쉬는 날인데 왔거나 와야 하는데 안 온 사람을 찾는다."""
    if not assigned:
        return []
    came = {row[0].split("-")[1] for row in visits if row[4] in ("done", "stopped")}
    posts = Counter(row[0].split("-")[1] for row in said if row[1] == "write")
    kinds: dict[str, list[list[str]]] = defaultdict(list)
    for row in assigned:
        kinds[row[3]].append(row)
    out = ["", "묶음              대상   올 사람   온 사람   잘못 온 사람   글"]
    for name, own in kinds.items():
        due = [row for row in own if row[4] != AWAY]
        wrong = sum(row[1] in came for row in own if row[4] == AWAY)
        seen = sum(row[1] in came for row in due)
        wrote = sum(posts[row[1]] for row in own)
        out.append(f"{TABLE[name][0]:<12}{len(own):>6}{len(due):>9}{seen:>9}{wrong:>12}{wrote:>7}")
    return out
