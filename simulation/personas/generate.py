"""수집 데이터 분포(archetype_stats.json) + 원본 CSV 틀(member-personas.source.csv) → 가상 페르소나 CSV

- 활동 유형·관심사·말투·게시 빈도·팔로워 규모·글 길이·동영상/해시태그 비율: 수집 데이터(작성자 16,761명) 분포에서 뽑는다.
- 직업·나이·접속 요일·시간대·글/댓글 습관 문구: 원본 CSV를 틀로 쓴다(수집 시각은 수집기 가동 시간이라 쓸 수 없음).
- 실제 사용자의 이름·소개글·문장은 쓰지 않는다. 모두 새로 만든 가상 인물이다.

    python generate.py [--n 150] [--seed 7]   → personas_data.csv
"""

from __future__ import annotations

import argparse
import csv
import json
import random
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent
STATS = json.loads((ROOT / "archetype_stats.json").read_text(encoding="utf-8"))
with (ROOT / "member-personas.source.csv").open(encoding="utf-8-sig") as f:
    REF = [r for r in csv.DictReader(f) if r.get("핸들")]

INTEREST_KO = {
    "ART": "그림·일러스트",
    "PHOTO": "사진",
    "PET": "반려동물",
    "NATURE": "자연·새·꽃",
    "PLANT": "식물 가꾸기",
    "BOOK": "책·글쓰기",
    "MUSIC": "음악",
    "FILM": "영화·애니",
    "GAME": "게임·인디 개발",
    "FOOD": "요리·맛집",
    "CAFE": "커피·카페",
    "CRAFT": "공예",
    "FITNESS": "운동",
    "TECH": "IT·개발",
    "TRAVEL": "여행",
    "SPORTS": "스포츠 관람",
    "FASHION": "패션",
    "DAILY_LIFE": "일상",
}
SUFFIX = {
    "ART": ("sketch", "스케치"),
    "PHOTO": ("lens", "렌즈"),
    "PET": ("paws", "발바닥"),
    "NATURE": ("sky", "하늘"),
    "PLANT": ("garden", "정원"),
    "BOOK": ("reads", "책갈피"),
    "MUSIC": ("vinyl", "턴테이블"),
    "FILM": ("cinema", "극장"),
    "GAME": ("pixel", "픽셀"),
    "FOOD": ("cooks", "키친"),
    "CAFE": ("brews", "로스터"),
    "CRAFT": ("clay", "흙손"),
    "FITNESS": ("runs", "러너"),
    "TECH": ("dev", "개발일지"),
    "TRAVEL": ("trip", "여행가방"),
    "SPORTS": ("fan", "응원석"),
    "FASHION": ("fit", "옷장"),
    "DAILY_LIFE": ("days", "하루"),
}
PREFIX = [
    ("bori", "보리"),
    ("dal", "달"),
    ("darae", "다래"),
    ("kong", "콩"),
    ("moka", "모카"),
    ("naru", "나루"),
    ("noeul", "노을"),
    ("sol", "솔"),
    ("yeoul", "여울"),
    ("yuja", "유자"),
    ("haru", "하루"),
    ("nabi", "나비"),
    ("byeol", "별"),
    ("gaeul", "가을"),
    ("sori", "소리"),
    ("dodam", "도담"),
    ("ieum", "이음"),
    ("purun", "푸른"),
    ("hayan", "하얀"),
    ("seoul", "서울"),
    ("ttangkong", "땅콩"),
    ("gyul", "귤"),
    ("bam", "밤"),
    ("ddeok", "떡"),
    ("mulgyeol", "물결"),
    ("chorong", "초롱"),
    ("dasom", "다솜"),
    ("saebom", "새봄"),
    ("onnuri", "온누리"),
    ("ari", "아리"),
]
BIO = {
    "ART": "틈날 때마다 작은 그림을 그려요.",
    "PHOTO": "지나가다 멈춘 장면을 찍어 둡니다.",
    "PET": "같이 사는 {pet}의 하루를 기록해요.",
    "NATURE": "하늘이랑 길가 꽃을 자주 올려요.",
    "PLANT": "베란다 화분이 하나씩 늘고 있어요.",
    "BOOK": "읽은 책에서 남은 문장을 모아요.",
    "MUSIC": "요즘 반복해서 듣는 노래를 적어 둡니다.",
    "FILM": "본 영화랑 애니 감상을 남겨요.",
    "GAME": "퇴근 후엔 게임, 주말엔 작은 게임을 만들어요.",
    "FOOD": "냉장고 사정에 맞춰 밥을 차려요.",
    "CAFE": "동네 카페랑 집 커피를 번갈아 마셔요.",
    "CRAFT": "손으로 만드는 걸 좋아해요. 뜨개와 흙 사이.",
    "FITNESS": "천천히라도 꾸준히 움직이는 중.",
    "TECH": "만들다 막힌 것과 풀린 것을 적어요.",
    "TRAVEL": "다녀온 곳보다 가고 싶은 곳이 더 많아요.",
    "SPORTS": "응원하는 팀 경기는 꼭 챙겨 봐요.",
    "FASHION": "오늘 입은 옷과 산 것들 기록.",
    "DAILY_LIFE": "별일 없는 하루도 적어 두는 편이에요.",
}
TOPICS = {
    "ART": [
        "새로 산 펜",
        "낙서장 한 쪽",
        "색 고르다 멈춘 순간",
        "오늘의 크로키",
        "좋아하는 캐릭터 팬아트",
    ],
    "PHOTO": ["역광 사진", "골목 그림자", "출근길 하늘", "필름 현상 결과", "흔들린 사진"],
    "PET": ["산책길 냄새 맡기", "낮잠 자세", "간식 앞 표정", "새 장난감", "창가 자리"],
    "NATURE": ["오늘의 노을", "길가 들꽃", "전깃줄 위 새", "비 갠 하늘", "계절 바뀌는 나무"],
    "PLANT": ["새잎", "분갈이", "햇빛 드는 시간", "물 준 뒤 흙색", "꺾꽂이 뿌리"],
    "BOOK": ["밑줄 친 문장", "다 읽은 책 탑", "도서관 반납일", "책갈피", "읽다 만 장"],
    "MUSIC": ["오늘의 반복 재생곡", "공연 후기", "플레이리스트", "이어폰 한쪽", "가사 한 줄"],
    "FILM": ["주말에 본 영화", "다시 본 장면", "극장 맨 뒷줄", "이번 분기 애니", "OST"],
    "GAME": ["진행 중인 게임", "개발 중인 화면", "버그 하나 잡은 날", "도트 작업", "보스전 실패"],
    "FOOD": ["냉장고 털이", "오늘 저녁", "실패한 계란", "동네 빵집", "도시락 반찬"],
    "CAFE": ["오늘의 원두", "새로 간 카페", "라떼 아트 실패", "창가 자리", "드립 온도"],
    "CRAFT": ["뜨다 만 목도리", "삐뚤어진 그릇", "실 색 고르기", "완성품 첫 컷", "재료 정리"],
    "FITNESS": ["오늘 달린 거리", "운동 후 간식", "새 운동화", "비 오는 날 홈트", "기록 갱신 실패"],
    "TECH": ["오늘 고친 버그", "새로 써 본 도구", "사이드 프로젝트", "키보드", "배포 성공"],
    "TRAVEL": ["다음 여행지 후보", "여행 짐 싸기", "기차 창밖", "현지 시장", "숙소 창문"],
    "SPORTS": ["어제 경기", "응원 유니폼", "직관 좌석", "선수 기록", "하이라이트"],
    "FASHION": ["오늘의 코디", "새로 산 신발", "옷장 정리", "계절 옷 꺼내기", "액세서리"],
    "DAILY_LIFE": ["출근길", "점심 메뉴", "퇴근 후 저녁", "주말 계획", "오늘 들은 말"],
}
PETS = [
    ("개", ["흰 단모에 갈색 귀", "검은 곱슬털", "크림색 장모", "황구 단모, 말린 꼬리"]),
    ("고양이", ["회색 줄무늬", "삼색 털, 짧은 꼬리", "검은 단모, 노란 눈", "흰 털에 파란 눈"]),
]
PET_NAMES = ["콩떡", "두부", "보리", "호두", "깨", "모찌", "구름", "단추", "누룽지", "솜이"]
STYLE = {
    "RECORDER": "사진 위주 기록형",
    "DAILY": "짧은 일상 공유형",
    "WEEKENDER": "주말에 몰아서 기록",
    "CURATOR": "저장 후 가끔 후기 작성",
    "TALKER": "댓글로 대화하는 편",
    "PET_DIARY": "반려동물 일지형",
}
# 인스타 분위기 보정: Bluesky에 많은 그림·개발·게임은 낮추고 카페·요리·패션·여행·반려동물은 높인다
INSTA = {
    "CAFE": 4,
    "FOOD": 4,
    "FASHION": 4,
    "TRAVEL": 3,
    "PET": 2,
    "PHOTO": 2,
    "PLANT": 2.5,
    "FITNESS": 2,
    "CRAFT": 2,
    "NATURE": 1.5,
    "MUSIC": 1.2,
    "FILM": 1,
    "BOOK": 1,
    "SPORTS": 1,
    "ART": 0.7,
    "GAME": 0.5,
    "TECH": 0.4,
    "DAILY_LIFE": 0.6,
}
WEEKLY = {
    "light": 2,
    "regular": 5,
    "heavy": 10,
    "power": 14,
}  # 게시/주 (블루스카이 빈도를 인스타 수준으로 낮춤)
CASUAL = {  # 반말 변형
    "T01": "반말 짧은 문장. 바꿔 본 조건 하나만 짚는다.",
    "T02": "반말 일기체. 빛·소리 같은 감각어를 쓴다.",
    "T03": "다정한 반말. 질문은 한 번에 하나.",
    "T04": "편한 반말. 가끔 이모지 하나로 끝낸다.",
    "T05": "담백한 반말. 감탄사와 이모지는 드물다.",
    "T06": "경쾌한 반말. 궁금하면 바로 묻는다.",
    "T07": "본문은 메모체, 댓글도 반말.",
    "T08": "반말에 ㅋㅋ를 자주 섞는다.",
    "T09": "짧은 반말. 순서와 숫자를 쓴다.",
    "T10": "짧은 반말. 눈에 띈 디테일부터 말한다.",
}


def wpick(rng: random.Random, dist: dict) -> str:
    items = [(k, v) for k, v in dist.items() if v > 0]
    total = sum(v for _, v in items)
    x = rng.random() * total
    for k, v in items:
        x -= v
        if x <= 0:
            return k
    return items[-1][0]


def norm_interest(k: str) -> str:
    return "DAILY_LIFE" if k in ("HOLIDAY", None) else k


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=150)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument(
        "--profile",
        choices=["insta", "data"],
        default="insta",
        help="관심사 가중치: insta 보정 / data 그대로",
    )
    ap.add_argument("--out", default="personas_data.csv")
    args = ap.parse_args()
    rng = random.Random(args.seed)
    by_type = STATS["by_type"]
    type_w = {t: v["n"] for t, v in by_type.items()}
    weight = INSTA if args.profile == "insta" else {}

    def reweight(dist: dict) -> dict:
        c = Counter()
        for k, v in dist.items():
            c[norm_interest(k)] += v
        for k in INTEREST_KO:  # 데이터에 거의 없던 분야도 최소 가중치
            c[k] = max(c[k], 20)
        return {k: v * weight.get(k, 1) for k, v in c.items()}

    overall_int = Counter(reweight(STATS["overall"]["main_interest"]))
    ko_tone = STATS["ko"]["tone"]
    polite = STATS["ko_formality"]["mostly_polite"]
    casual = STATS["ko_formality"]["mostly_casual"]

    # 원본 CSV에서 말투 톤별 문구·습관, 직업별 접속 패턴
    from build import tone_of  # 같은 폴더

    tone_bank: dict[str, list[dict]] = {}
    for r in REF:
        code, _ = tone_of(r["말투"])
        tone_bank.setdefault(code, []).append(r)
    jobs = [r["직업"] for r in REF if not r["반려동물_관계"]]
    sched_by_job: dict[str, list[tuple[str, str]]] = {}
    for r in REF:
        sched_by_job.setdefault(r["직업"], []).append((r["주_이용일"], r["주_이용시간_KST"]))
    all_sched = [(r["주_이용일"], r["주_이용시간_KST"]) for r in REF if not r["반려동물_관계"]]
    extra_jobs = {
        "TECH": "백엔드 개발자",
        "GAME": "게임 클라이언트 개발자",
        "ART": "웹툰 어시스턴트",
        "FASHION": "의류 MD",
        "SPORTS": "체육 교사",
        "TRAVEL": "여행사 상담원",
        "PET": "동물병원 코디네이터",
    }
    ages = [int(r["나이_만"]) for r in REF]

    used: set[str] = set()
    rows = []
    for _ in range(1, args.n + 1):
        ptype = wpick(rng, type_w)
        st = by_type[ptype]
        main_i = "PET" if ptype == "PET_DIARY" else wpick(rng, reweight(st["main_interest"]))
        sub_pool = {k: v for k, v in overall_int.items() if k not in (main_i, "DAILY_LIFE", "PET")}
        for pair in st["pair"]:  # 데이터에서 자주 같이 나온 조합에 가중치
            a, b = pair.split("+")
            if a == main_i and b in sub_pool:
                sub_pool[b] = sub_pool[b] * 3
        sub_i = wpick(rng, sub_pool)
        tone = wpick(rng, Counter(st["tone"]) + Counter(ko_tone))  # 유형 분포 + 한국어 사용자 분포
        is_casual = rng.random() < casual / (polite + casual)
        ref = rng.choice(tone_bank.get(tone) or tone_bank["T05"])
        speech = CASUAL.get(tone, ref["말투"]) if is_casual else ref["말투"]
        freq = wpick(rng, {k: v for k, v in st["freq"].items() if k != "unknown"})
        fol = wpick(rng, st["fol"])

        job = (
            extra_jobs[main_i] if main_i in extra_jobs and rng.random() < 0.5 else rng.choice(jobs)
        )
        days, slot = rng.choice(sched_by_job.get(job) or all_sched)
        age = rng.choice(ages) + rng.randint(-2, 2)
        if "학생" in job or "대학원" in job:
            age = rng.randint(20, 27)

        pre = rng.choice(PREFIX)
        handle = f"{pre[0]}_{SUFFIX[main_i][0]}"
        width = 99
        while handle in used:  # 겹치면 숫자를 붙이고, 많이 겹치면 숫자 범위를 넓힘
            handle = f"{pre[0]}{rng.randint(2, width)}_{SUFFIX[main_i][0]}"
            width = min(width * 2, 10**7)
        used.add(handle)
        nick = f"{pre[1]}{SUFFIX[main_i][1]}"

        pet_rel = pet_name = species = look = ""
        if main_i == "PET":
            pet_rel = "보호자"
            species, looks = rng.choice(PETS)
            pet_name, look = rng.choice(PET_NAMES), rng.choice(looks)
        bio = BIO[main_i].format(pet=pet_name or "친구") + " " + BIO[sub_i].split(".")[0] + "."

        def rng_q(key: str, st: dict = st) -> float:
            q = st.get(key) or {"p25": 0, "p75": 0}
            return round(rng.uniform(q["p25"], q["p75"]), 2)

        def rate(key: str, k: float, st: dict = st) -> float:
            # 작성자당 글이 1~2개라 사분위는 0/1로 쏠림 → 유형 평균(한국어 평균과 반반)에 말투 계수
            m = (st[key]["mean"] + STATS["ko"][key]["mean"]) / 2
            return round(min(0.8, m * k * rng.uniform(0.7, 1.3)), 2)

        text_len = int(rng_q("text_len"))
        rows.append(
            {
                "핸들": handle,
                "닉네임": nick,
                "기존_자기소개": bio,
                "직업": job,
                "나이_만": age,
                "주_관심사": INTEREST_KO[main_i],
                "보조_관심사": INTEREST_KO[sub_i],
                "성격": ref["성격"],
                "말투": speech,
                "주_이용일": days,
                "주_이용시간_KST": slot,
                "SNS_이용_스타일": STYLE[ptype],
                "자주_다루는_소재": rng.choice(TOPICS[main_i]),
                "게시글_작성_습관": ref["게시글_작성_습관"],
                "댓글_작성_습관": ref["댓글_작성_습관"],
                "반려동물_관계": pet_rel,
                "반려동물_이름": pet_name,
                "종": species,
                "개체_외형": look,
                # ── 수집 데이터에서 온 값 ──
                "데이터_유형": ptype,
                "데이터_관심사": f"{main_i}+{sub_i}",
                "데이터_말투톤": tone,
                "반말": "Y" if is_casual else "N",
                "게시_빈도등급": freq,
                "주간_게시수": WEEKLY[freq],
                "팔로워_규모": fol,
                "글자수_목표": max(8, text_len),
                "동영상_비율": rng_q("video_ratio"),
                "해시태그_수": round(rng_q("hashtags")),
                "이모지_확률": rate(
                    "emoji", 2.0 if tone == "T04" else 0.3 if tone == "T05" else 1.0
                ),
                "웃음표현_확률": rate("laugh", 3.0 if tone == "T08" else 0.5),
                "질문_확률": rate("question", 2.0 if tone in ("T03", "T06") else 1.0),
            }
        )

    with (ROOT / args.out).open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    print(f"{len(rows)}명 → {args.out}")
    print("유형", Counter(r["데이터_유형"] for r in rows))
    print("관심사", Counter(r["주_관심사"] for r in rows).most_common())
    print(
        "빈도", Counter(r["게시_빈도등급"] for r in rows), "반말", Counter(r["반말"] for r in rows)
    )


if __name__ == "__main__":
    main()
