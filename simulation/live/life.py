"""사람마다 다른 하루. 언제 들어와 얼마나 머무는지, 무엇을 좋아하는지, 오늘은 바쁜지를 정한다.

    "life": {"people": [[700, 899]]}

적은 번호의 회원만 방문을 다시 짠다(양 끝 포함). 나머지 회원의 계획은 켜기 전과 같다.
한 방문은 '집중해서 보기 + 쉬기'의 묶음(stints)이고, 쉬는 동안에는 화면처럼 확인만 한다.
회원 표에 있는 값(직업, 활동창, 보조 관심사, 게시하는 요일, 하루 좋아요 수, 반응 대상)을 먼저 쓴다.
아래 비율과 시간은 모두 실제 데이터가 쌓이기 전의 가정값이다.
"""

from __future__ import annotations

import math
import random
from collections import defaultdict
from datetime import date, datetime

import rules
import scenario
from scenario import plan_day

# 이름: (보고서에 쓸 이름, 비율)
STYLES = {
    "brief": ("잠깐씩 자주", 0.35),
    "evening": ("저녁에 몰아서", 0.25),
    "long": ("몇 시간 머묾", 0.12),
    "open": ("켜 두고 딴일", 0.13),
    "rare": ("가끔 옴", 0.15),
}
STUDENT_LONG = 2  # 학생은 몇 시간 머무는 사람이 이만큼 더 많다
# 집중해서 보는 시간과 쉬는 시간(분). 쉬는 시간이 30분을 넘으면 화면은 새 이용으로 센다
FOCUS = {"evening": (6, 18), "long": (5, 20), "open": (1, 4)}
REST = {"evening": (1, 6), "long": (2, 15), "open": (8, 25)}
RARE_DAY = 0.35  # 가끔 오는 사람이 하루에 들어올 확률
USUAL_VISITS = (
    2.5  # life를 켜지 않은 회원이 하루에 들어오는 횟수의 어림. 방문당 댓글 한도를 나눌 때 쓴다
)
TALK = 1.0  # 읽은 글당 댓글을 켜지 않은 회원과 맞추는 배수. 친한 사람과 피로 때문에 달라지는 만큼을 되돌린다
SEARCH_MOST = 6  # 오래 볼수록 더 찾지만 평소의 이만큼까지만 찾는다
ABSENT = (0.5, 1.5)  # 결석할 확률은 사람마다 표의 값의 이만큼이다. 평균은 표와 같다
LIKES = 8.6  # 회원 표의 하루 좋아요 수의 평균. 이보다 많이 누르는 사람은 더, 적게 누르는 사람은 덜 누른다
# 그날의 형편: (확률, 이용 시간 배수, 반응 배수)
MOODS = {"busy": (0.2, 0.5, 0.85), "usual": (0.6, 1.0, 1.0), "free": (0.2, 1.4, 1.1)}
CHECK_BACK = 0.5  # 글을 올린 뒤 반응을 보러 잠깐 다시 오는 비율
LOVES = (2.0, 1.6, 1.3)  # 첫째, 둘째, 셋째 관심사 글에 반응하는 배수
HATES = 0.3  # 싫어하는 소재의 글에 반응하는 배수
# 글을 많이 쓰는 사람과 적게 쓰는 사람의 차이. 하루 세 개까지만 써서 전체는 조금 줄어든다
WRITERS = 0.7
SEARCH_SHARE = (6, 3, 1)  # 검색어를 관심사에서 고르는 비중
FRIENDS = (5, 15)

# 일어나는 때, 일을 시작하고 마치는 때, 자는 때(시). 24가 넘으면 다음 날이다.
RHYTHMS = {
    "early": (4.5, 5.5, 14.5, 22.5),
    "office": (6.8, 9, 18, 24),
    "lesson": (8.5, 13, 20.5, 24.8),
    "free": (9, 10.5, 19, 25.5),
    "study": (8, 10, 17, 25.7),
}
JOBS = {
    "early": ("제과사", "꽃시장 판매원", "카페 오픈 매니저"),
    "lesson": ("피아노 강사", "학원 강사", "방과후 미술 강사"),
    "free": (
        "프리랜서 일러스트레이터", "독립 번역가", "교정 편집자", "온라인 상점 운영자", "웹툰 어시스턴트",
    ),
    "study": ("대학생", "대학원생", "시각디자인과 학생"),
}  # fmt: skip
RHYTHM_OF = {job: name for name, jobs in JOBS.items() for job in jobs}
SECOND = {
    "사진": "PHOTO", "그림·일러스트": "ART", "요리·맛집": "FOOD", "여행": "TRAVEL", "책·글쓰기": "BOOK",
    "자연·새·꽃": "NATURE", "음악": "MUSIC", "영화·애니": "FILM", "운동": "FITNESS", "커피·카페": "CAFE",
    "IT·개발": "TECH", "게임·인디 개발": "GAME", "식물 가꾸기": "PLANT", "스포츠 관람": "SPORTS",
    "공예": "CRAFT", "패션": "FASHION",
}  # fmt: skip
LAST = (
    24 * 60 - 3
)  # 자정을 넘기면 다음 날 계획이 늦게 시작한다. 밤을 새우는 사람은 0시대에 다시 온다


def people(conf: dict) -> list[int]:
    return sorted({n for first, last in conf["people"] for n in range(first, last + 1)})


def steady(conf: dict, account: int) -> dict | None:
    """매일 거의 다 와야 하는 회원의 설정. 빠질 날에도 stay만큼 오고 가끔 오는 사람은 rare만큼만 둔다."""
    one = conf.get("steady")
    return one if one and any(a <= account <= b for a, b in one["people"]) else None


def person(p: dict, seed: int, often: dict | None = None) -> dict:
    """날이 바뀌어도 같은 것."""
    rng = random.Random(f"life-{seed}-{p['persona_id']}")
    student = p.get("생활단계") == "학생"
    share = [s * (STUDENT_LONG if student and k == "long" else 1) for k, (_, s) in STYLES.items()]
    shift = rng.gauss(0, 0.5)  # 같은 직업이라도 조금씩 이르거나 늦다
    loves = [p["관심사_클러스터"], SECOND.get(p.get("보조_관심사") or "")]
    loves = list(dict.fromkeys(name for name in loves if name))
    others = [name for name in plan_day.SEARCH_TERMS if name not in loves and name != "DAILY"]
    rng.shuffle(others)
    more = rng.random() < 0.5  # 관심사는 둘이나 셋이다
    age = float(p.get("나이_만") or 30)
    style = rng.choices(list(STYLES), share)[0]
    if often and style == "rare":  # 다른 회원과 다른 값이 흔들리지 않게 난수를 따로 쓴다
        again = random.Random(f"steady-{seed}-{p['persona_id']}")
        if again.random() >= often["rare"] / STYLES["rare"][1]:
            style = again.choices(list(STYLES)[:-1], share[:-1])[0]
    return {
        "style": style,
        "day": [hour + shift for hour in RHYTHMS[RHYTHM_OF.get(p.get("직업"), "office")]],
        "absent": float(p.get("결석_확률") or 0) * rng.uniform(*ABSENT),
        "jitter": float(p.get("시각_흔들기_분") or 0) * rng.uniform(*ABSENT),
        "loves": (loves := loves + others[: max(0, 2 + more - len(loves))]),
        "pull": dict(zip(loves, LOVES, strict=False))
        | dict.fromkeys(others[3 : 3 + rng.randint(1, 2)], HATES),
        "speed": rules.lognormal(rng, 0.25) * (1 + (age - 30) * 0.005),
        "like": rules.lognormal(rng, 0.45)
        * math.sqrt(float(p.get("하루_좋아요수") or LIKES) / LIKES),
        "detail": rules.lognormal(rng, 0.3),
        "search": rules.lognormal(rng, 0.4),
        "write": rules.lognormal(rng, WRITERS),
    }


def friends(account: int, personas: list[dict], among: list[int], seed: int) -> list[str]:
    """회원 표의 반응 대상대로 고른다. 같은 주 관심사 50%, 같은 보조 관심사 25%, 아무나 25%."""
    rng, me = random.Random(f"friends-{seed}-{account}"), personas[account]
    pool = [personas[n] for n in among if n != account]
    same = {
        key: [p for p in pool if p.get(key) and p.get(key) == me.get(key)]
        for key in ("관심사_클러스터", "보조_관심사")
    }
    wanted, out = min(len(pool), rng.randint(*FRIENDS)), set()
    while len(out) < wanted:
        group = rng.choices((*same.values(), pool), (50, 25, 25))[0]
        out.add(rng.choice(group or pool)["핸들"])
    return sorted(out)


def blocks(p: dict, me: dict, rest: bool) -> dict[str, list[tuple[float, float, float]]]:
    """깨어 있는 때를 (시작, 끝, 비중)으로 나눈다. 단위는 분이다."""
    wake, begin, end, sleep = (hour * 60 for hour in me["day"])
    window = p["쉬는날_창"] if rest and p["쉬는날_창"] else p["활동창"]
    low, high = plan_day.window(window)
    window = (low - me["jitter"], high + me["jitter"], 2)
    late = [(0, sleep - 24 * 60, 0.5)] if sleep > 24 * 60 + 15 else []
    night = min(sleep, LAST)
    if rest:
        evening = [(18 * 60, night, 2)]
        day = [(wake + 90, 12 * 60, 0.7), (13 * 60, 18 * 60, 1)]
        return {"any": [window, *late, *day, *evening], "evening": evening, "day": day[1:]}
    evening = [(end + 60, night, 2)]
    lunch = 12 * 60 if begin < 11.5 * 60 else begin - 60
    day = [
        (begin - 70, begin - 10, 1),  # 출근길
        (lunch, lunch + 60, 1),
        (begin + 30, end - 30, 0.4),  # 일하다가 잠깐
        (end, end + 60, 1),  # 퇴근길
    ]
    return {"any": [window, *late, *day, *evening], "evening": evening, "day": [day[2]]}


def wishes(style: str, rest: bool, rng: random.Random, by: float) -> list[tuple[str, str, float]]:
    """오늘 하고 싶은 이용. (어느 때, 보는 방식, 길이). by는 바쁘거나 한가한 정도다."""
    brief = lambda most=6: ("any", "brief", rng.uniform(2, most))  # noqa: E731
    if style == "brief":
        return [brief() for _ in range(max(1, round(rng.randint(4, 8) * by)))]
    if style == "evening":
        out = [("evening", "evening", rng.uniform(30, 80) * by)]
        return out + [brief() for _ in range(rng.random() < 0.4)]
    if style == "long":
        out = [("evening", "long", rng.uniform(120, 240) * by)]
        if rest:
            out.append(("day", "long", rng.uniform(100, 200) * by))
        return out + [brief() for _ in range(rng.randint(0, 2))]
    if style == "open":
        return [("day", "open", rng.uniform(120, 300) * by), brief(), brief()]
    return [brief(12) for _ in range(rng.randint(1, 2))]


def place(wanted: list, spots: dict, rng: random.Random) -> list[tuple[float, float, str]]:
    """겹치지 않고 30분 넘게 떨어진 때에 놓는다. 자리가 없으면 줄이고, 그래도 없으면 하지 않는다."""
    out: list[tuple[float, float, str]] = []
    for when, way, length in sorted(wanted, key=lambda wish: -wish[2]):
        for _ in range(20):
            options = spots[when]
            low, high, _ = rng.choices(options, [weight for *_, weight in options])[0]
            low, high = max(0, low), min(LAST, high)
            size = min(length, high - low)
            if size < 2:
                continue
            start = rng.uniform(low, high - size)
            gap = scenario.VISIT_GAP
            if all(start > b + gap or start + size < a - gap for a, b, _ in out):
                out.append((start, start + size, way))
                break
    return sorted(out)


def stints(way: str, minutes: float, rng: random.Random) -> list[list[int]]:
    """[집중해서 보는 초, 쉬는 초]의 묶음. 마지막에는 쉬지 않는다."""
    left, out = minutes * 60, []
    if way not in FOCUS:
        return [[round(left), 0]]
    while True:
        focus = rng.uniform(*FOCUS[way]) * 60
        rest = rng.uniform(*REST[way]) * 60
        if left <= focus + rest + 60:
            return [*out, [round(max(60, min(left, focus))), 0]]
        out.append([round(focus), round(rest)])
        left -= focus + rest


def pace(habit) -> float:
    """글 하나에 쓰는 시간(초)의 어림. 댓글과 검색을 고르게 나눌 때만 쓴다."""
    seen = habit.seconds * 1.6
    return habit.skip * 0.3 + (1 - habit.skip) * (seen + habit.detail * (seen * 1.5 + 3)) + 0.45


def queries(p: dict, me: dict, count: int, rng: random.Random) -> list[str]:
    mine = me["loves"]
    return [
        plan_day.search_query(rng, p | {"관심사_클러스터": name})
        for name in rng.choices(mine, SEARCH_SHARE[: len(mine)], k=count)
    ]


def posts_today(p: dict, day: date, rng: random.Random, level: float) -> int:
    """게시하는 요일을 지킨다. 주말에 몰아 쓰는 사람은 평일에 쓰지 않는다."""
    days = p.get("게시_요일_cron") or "0-6"
    count = sum(plan_day.in_cron_dow(days, date.fromordinal(n)) for n in range(1, 8)) or 1
    expected = float(p.get("주간_게시수") or 0) / count * level
    if not plan_day.in_cron_dow(days, day):
        expected *= float(p.get("쉬는날_게시배율") or 0)
    return min(3, plan_day.poisson(rng, expected))


def one_day(
    account: int,
    p: dict,
    day: date,
    holidays: set[date],
    seed: int,
    social: float,
    joins: bool,
    often: dict | None = None,
) -> list[dict]:
    me = person(p, seed, often)
    rng = random.Random(f"life-{seed}-{day}-{p['persona_id']}")
    comes = rng.random() < (RARE_DAY if me["style"] == "rare" else 1 - me["absent"])
    if often and not comes and me["style"] != "rare":
        comes = random.Random(f"stay-{seed}-{day}-{p['persona_id']}").random() < often["stay"]
    if not (comes or joins):
        return []
    rest = scenario.day_kind(p, day, holidays) != "active"
    mood = rng.choices(list(MOODS), [share for share, *_ in MOODS.values()])[0]
    _, by, warm = MOODS[mood]
    spots = blocks(p, me, rest)
    times = place(wishes(me["style"], rest, rng, by), spots, rng)
    if not times:
        return []
    habit = scenario.HABITS[p["활동_유형"]]
    # 글은 게시 창에 가까운 방문에서 쓴다.
    writes = posts_today(p, day, rng, social * me["write"]) if social else 0
    low, high = plan_day.window(p.get("게시_창") or p["활동창"])
    near = sorted(range(len(times)), key=lambda n: abs(times[n][0] - (low + high) / 2))
    writing = set(near[:writes])
    for n in sorted(writing):
        back = times[n][1] + rng.uniform(31, 70)
        room = [a for a, *_ in times if a > times[n][1]]
        if rng.random() < CHECK_BACK and back + 34 < min([*room, LAST + 31]):
            times.append((back, back + rng.uniform(1.5, 4), "check"))
    made = [(*time, n in writing) for n, time in enumerate(times)]
    made.sort()
    plans = [stints(way, b - a, rng) for a, b, way, _ in made]
    focus = [sum(look for look, _ in each) for each in plans]
    share = [each / sum(focus) for each in focus]
    each_post = pace(habit) * me["speed"]
    energy = rules.lognormal(
        random.Random(f"energy-{seed}-{p['persona_id']}"), rules.MEASURED["person_spread"]
    )
    comments = (
        float(p.get("하루_댓글수") or 0) * min(energy, rules.ASSUMED["energy_limit"]) * social
    )
    # 댓글과 검색은 읽은 양에 따라 는다. 켜지 않은 회원이 하루에 보는 글 수를 1로 본다.
    usual = habit.views * (scenario.REST_SHARE if rest else 1)
    read = [each / each_post / usual for each in focus]
    most = rules.ASSUMED["comments_a_visit"]
    level = min(comments, most * USUAL_VISITS) * TALK
    finds = queries(p, me, plan_day.poisson(
        rng, float(p.get("하루_검색수") or 0) * me["search"] * min(sum(read), SEARCH_MOST)), rng)  # fmt: skip
    asked: dict[int, list[str]] = defaultdict(list)
    for query in finds:
        asked[rng.choices(range(len(made)), share)[0]].append(query)
    midnight = datetime(day.year, day.month, day.day, tzinfo=plan_day.KST).timestamp()
    out, before = [], midnight - 12 * 3600
    for n, (start, _, way, writes) in enumerate(made):
        desk = 0.8 if way == "open" else 0.15
        visit = {
            "id": f"{day:%m%d}-{p['persona_id']}-{n + 1}",
            "account": account,
            "member": scenario.member(p),
            "join": joins and n == 0,
            "start": midnight + start * 60,
            "type": p["활동_유형"],
            "interest": p["관심사_클러스터"],
            "device": "desktop" if rng.random() < desk else "mobile",
            "tab": rng.choices(("recommended", "latest", "following"), (6, 2, 2))[0],
            "views": max(1, round(focus[n] / each_post)),
            "queries": asked[n],
            "badges": True,
            "life": {
                "style": me["style"],
                "stints": plans[n],
                "speed": me["speed"],
                "like": me["like"] * warm,
                "detail": me["detail"],
                "pull": me["pull"],
                "since": before,  # 이때부터 온 알림만 새 알림이다
                "check": way == "check",
                "bio": p.get("기존_자기소개") or "",
            },
        }
        if social:
            visit["social"] = {
                "comments": level * warm * read[n],
                "most": round(most * max(1, read[n] * USUAL_VISITS)),
                "post": writes,
                "answer": float(p.get("답댓글_확률") or 0),
                "topic": p.get("자주_다루는_소재") or "일상",
                "casual": p.get("반말") == "Y",
            }
        before = midnight + start * 60
        out.append(visit)
    return out


def apply(
    visits: list[dict],
    personas: list[dict],
    conf: dict,
    day: date,
    holidays: set[date],
    config: dict,
) -> list[dict]:
    """정한 회원의 방문만 다시 짠다. personas는 오늘까지 가입하는 회원이다."""
    who = people(conf)
    if not who or who[-1] >= len(personas):
        raise SystemExit(f"life의 people은 0번부터 {len(personas) - 1}번까지입니다.")
    if groups := config.get("groups"):
        first = groups["first"]
        if set(who) & set(range(first, first + sum(groups["sizes"].values()))):
            raise SystemExit("life와 groups의 회원이 겹칩니다.")
    joining = {visit["account"] for visit in visits if visit["join"]}
    chosen = set(who)
    out = [visit for visit in visits if visit["account"] not in chosen]
    for account in who:
        mine = one_day(
            account, personas[account], day, holidays, config["seed"],
            config.get("social", 0), account in joining, steady(conf, account),
        )  # fmt: skip
        close = friends(account, personas, who, config["seed"]) if mine else []
        for visit in mine:
            visit["life"]["friends"] = close
        out += mine
    return sorted(out, key=lambda visit: (visit["start"], visit["id"]))


def length(visit: dict) -> int:
    return sum(map(sum, visit["life"]["stints"]))


def come_back(visit: dict, now: float, visits: list[dict]) -> dict | None:
    """반응을 받은 사람이 나중에 잠깐 다시 오는 방문. visits는 그날의 계획이다.

    하루에 한 번만 하고, 그 사람의 다른 방문과 30분 넘게 떨어진 때에만 한다.
    """
    wanted = visit.pop("back", None)
    base = visit["id"].rsplit("-", 1)[0]
    if not wanted or visit["id"].endswith("-back"):
        return None
    start, gap = now + wanted, scenario.VISIT_GAP * 60
    size = random.Random(f"back-{visit['id']}").randint(60, 240)
    local = datetime.fromtimestamp(start, plan_day.KST)
    if (
        local.hour * 60 + local.minute > LAST - 5
        or local.day != datetime.fromtimestamp(now, plan_day.KST).day
    ):
        return None
    for other in visits:
        if other["account"] == visit["account"] and other.get("life") and other is not visit:
            if other["id"] == f"{base}-back":
                return None
            if other["start"] - gap < start + size and start < other["start"] + length(other) + gap:
                return None
    return (
        visit
        | {
            "id": f"{base}-back",
            "start": start,
            "join": False,
            "views": 20,
            "queries": [],
            "life": visit["life"] | {"stints": [[size, 0]], "since": now, "check": True},
        }
        | ({"social": visit["social"] | {"post": False}} if visit.get("social") else {})
    )


def rows(visits: list[dict]) -> list[tuple]:
    """보고서에 쓸 표. (방문, 이용 방식, 보기로 한 초)"""
    return [
        (v["id"], v["life"]["style"], sum(look for look, _ in v["life"]["stints"]))
        for v in visits
        if v.get("life")
    ]


def summary(planned: list[list[str]], visits: list[list[str]]) -> list[str]:
    if not planned:
        return []
    ran = {row[0]: float(row[3]) - float(row[2]) for row in visits if row[4] in ("done", "stopped")}
    use: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    long: dict[str, list[float]] = defaultdict(list)
    for visit, style, _ in planned:
        if visit in ran:
            use[style][visit.split("-")[1]] += ran[visit] / 60
            long[style].append(ran[visit] / 60)
    out = [
        "",
        "이용 방식       사람   방문   한 번(중앙값)   하루(중앙값)   1시간 이상   3시간 이상",
    ]
    middle = lambda values: sorted(values)[len(values) // 2]  # noqa: E731
    for style, (name, _) in STYLES.items():
        if day := list(use[style].values()):
            out.append(
                f"{name:<10}{len(day):>6}{len(long[style]):>7}{middle(long[style]):>13.0f}분"
                f"{middle(day):>13.0f}분{sum(m >= 60 for m in day):>11}{sum(m >= 180 for m in day):>13}"
            )
    return out
