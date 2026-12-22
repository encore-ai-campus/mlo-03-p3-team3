"""하루 행동 계획(게시·댓글·좋아요 시각)을 만든다. crontab에서 하루 한 번 실행하는 용도.

    python plan_day.py                 # 오늘(KST) 계획을 plans/YYYY-MM-DD.jsonl 로
    python plan_day.py --date 2026-12-26
    python plan_day.py --simulate 28   # 28일치를 돌려 시간대·요일별 분포만 출력(파일 안 씀)

실행기(run_due.py, 다음 단계)는 매분 이 파일에서 시각이 지난 항목을 꺼내 처리한다.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import random
import sys
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent

# 검색어: 관심사 클러스터별(70%) + 공통 유행어(30%). 띄어쓰기 변형·두 단어 조합으로 검색 부하를 다양하게.
SEARCH_TERMS = {
    "CAFE": ["홈카페", "라떼", "핸드드립", "원두 추천", "동네 카페", "디카페인"],
    "FOOD": ["집밥", "자취 요리", "냉장고 파먹기", "도시락", "빵집", "레시피"],
    "FASHION": ["오늘의 코디", "겨울 코트", "운동화", "데일리룩", "가방"],
    "TRAVEL": ["제주 여행", "부산 맛집", "당일치기", "기차 여행", "숙소 추천"],
    "PET": ["고양이", "강아지 산책", "간식", "반려동물 장난감", "냥스타그램"],
    "PHOTO": ["필름 카메라", "노을 사진", "출사", "골목 사진", "보정"],
    "PLANT": ["몬스테라", "분갈이", "베란다 텃밭", "식물 키우기", "새순"],
    "FITNESS": ["러닝", "자전거", "홈트", "필라테스", "10km"],
    "CRAFT": ["뜨개질", "도자기", "자수", "핸드메이드", "목도리"],
    "NATURE": ["노을", "하늘", "단풍", "벚꽃", "새"],
    "MUSIC": ["플레이리스트", "인디 밴드", "LP", "공연", "노래 추천"],
    "FILM": ["영화 추천", "넷플릭스", "애니", "OST", "극장"],
    "BOOK": ["책 추천", "독서 기록", "소설", "에세이", "밑줄"],
    "SPORTS": ["야구", "축구", "농구", "직관", "하이라이트"],
    "ART": ["일러스트", "드로잉", "그림 연습", "팬아트", "수채화"],
    "GAME": ["인디게임", "닌텐도", "도트", "게임 추천", "스팀"],
    "TECH": ["개발", "파이썬", "사이드 프로젝트", "키보드", "버그"],
    "DAILY": ["출근길", "점심 메뉴", "주말", "퇴근", "오늘"],
}
COMMON_TERMS = [
    "크리스마스",
    "연말",
    "눈",
    "맛집",
    "카페",
    "산책",
    "주말",
    "추천",
    "고양이",
    "커피",
]


def search_query(rng: random.Random, p: dict) -> str:
    if rng.random() < 0.3:
        return rng.choice(COMMON_TERMS)
    pool = SEARCH_TERMS.get(p["관심사_클러스터"]) or SEARCH_TERMS["DAILY"]
    q = rng.choice(pool)
    if rng.random() < 0.2:  # 두 단어 검색
        q = f"{q} {rng.choice(COMMON_TERMS)}"
    return q


KST = timezone(timedelta(hours=9))


def in_cron_dow(spec: str, d: date) -> bool:
    if not spec:
        return False
    dow = (d.weekday() + 1) % 7  # cron: 0=일
    for part in spec.split(","):
        if "-" in part:
            lo, hi = map(int, part.split("-"))
            if lo <= dow <= hi:
                return True
        elif int(part) == dow:
            return True
    return False


def window(text: str) -> tuple[int, int]:
    a, b = text.replace("–", "-").split("-")
    return int(a[:2]) * 60 + int(a[3:]), int(b[:2]) * 60 + int(b[3:])


def poisson(rng: random.Random, lam: float) -> int:
    limit, k, p = math.exp(-lam), 0, 1.0
    while True:
        p *= rng.random()
        if p <= limit:
            return k
        k += 1


def pick_times(rng: random.Random, win: tuple[int, int], n: int, jitter: int) -> list[int]:
    lo, hi = win[0] - jitter, win[1] + jitter
    return sorted(max(0, min(24 * 60 - 1, rng.randint(lo, hi))) for _ in range(n))


def plan_for(p: dict, d: date, rng: random.Random) -> list[dict]:
    active = in_cron_dow(p["활동_요일_cron"], d)
    off = in_cron_dow(p["쉬는날_요일_cron"], d)
    if not active and not off:
        return []
    if rng.random() < float(p["결석_확률"]):
        return []
    mult = 1.0 if active else float(p["쉬는날_활동배율"])
    win = window(p["활동창"] if active else (p["쉬는날_창"] or p["활동창"]))
    jitter = int(p["시각_흔들기_분"])
    acts: list[tuple[int, str]] = []

    # 게시: 주간 게시수를 게시 요일 수로 나눠 하루 기대값
    post_days = sum(in_cron_dow(p["게시_요일_cron"], d + timedelta(k)) for k in range(7)) or 1
    lam = float(p["주간_게시수"]) / post_days
    if in_cron_dow(p["게시_요일_cron"], d):
        pwin = window(p["게시_창"])
    else:  # 쉬는 날: 느지막이, 평소보다 적게(주말 나들이 글)
        lam *= float(p["쉬는날_게시배율"]) if off else 0.0
        pwin = win
    n = min(poisson(rng, lam), 3)
    acts += [(t, "post") for t in pick_times(rng, pwin, n, jitter)]
    acts += [
        (t, "comment")
        for t in pick_times(rng, win, poisson(rng, float(p["하루_댓글수"]) * mult), jitter)
    ]
    acts += [
        (t, "like")
        for t in pick_times(rng, win, poisson(rng, float(p["하루_좋아요수"]) * mult), jitter)
    ]
    acts += [
        (t, "search")
        for t in pick_times(rng, win, poisson(rng, float(p.get("하루_검색수") or 0) * mult), jitter)
    ]
    out = []
    for t, a in sorted(acts):
        row = {
            "date": d.isoformat(),
            "time": f"{t // 60:02d}:{t % 60:02d}",
            "persona_id": p["persona_id"],
            "handle": p["핸들"],
            "action": a,
        }
        if a == "search":
            row["query"] = search_query(rng, p)
        out.append(row)
    return out


def load(name: str = "personas_v2.csv") -> list[dict]:
    with (ROOT / name).open(encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")  # Windows 콘솔(cp949)에서 막대 문자 출력
    ap = argparse.ArgumentParser()
    ap.add_argument("--date")
    ap.add_argument("--simulate", type=int, default=0)
    ap.add_argument("--seed", type=int)
    ap.add_argument("--csv", default="personas_v2.csv")
    ap.add_argument("--users", type=int, help="앞에서부터 N명만 활동(부하 단계 확대용)")
    args = ap.parse_args()
    personas = load(args.csv)
    if args.users:
        personas = personas[: args.users]
    today = date.fromisoformat(args.date) if args.date else datetime.now(KST).date()

    if args.simulate:
        rng = random.Random(args.seed or 1)
        by_hour, by_dow, total = Counter(), Counter(), Counter()
        for k in range(args.simulate):
            d = today + timedelta(k)
            for p in personas:
                for a in plan_for(p, d, rng):
                    total[a["action"]] += 1
                    if a["action"] == "post":
                        by_hour[int(a["time"][:2])] += 1
                        by_dow["월화수목금토일"[d.weekday()]] += 1
        days = args.simulate
        print(f"{days}일 평균/일: " + ", ".join(f"{k} {v / days:.0f}" for k, v in total.items()))
        print(
            "게시 요일별(일평균):",
            {
                k: round(v / (days / 7), 1)
                for k, v in sorted(by_dow.items(), key=lambda x: "월화수목금토일".index(x[0]))
            },
        )
        print("게시 시간대별(일평균):")
        for h in range(24):
            v = by_hour[h] / days
            if v:
                print(f"  {h:02d}시 {v:5.1f} {'█' * round(v)}")
        return

    seed = args.seed if args.seed is not None else int(today.strftime("%Y%m%d"))
    rng = random.Random(seed)
    out = ROOT / "plans" / f"{today.isoformat()}.jsonl"
    out.parent.mkdir(exist_ok=True)
    rows = [a for p in personas for a in plan_for(p, today, rng)]
    rows.sort(key=lambda a: a["time"])
    with out.open("w", encoding="utf-8") as f:
        for a in rows:
            f.write(json.dumps(a, ensure_ascii=False) + "\n")
    c = Counter(a["action"] for a in rows)
    print(f"{today} 계획 {len(rows)}건 → {out.name}: {dict(c)}")


if __name__ == "__main__":
    main()
