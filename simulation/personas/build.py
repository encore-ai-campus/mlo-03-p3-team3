"""member-personas.source.csv → 분류·행동 규칙을 붙인 personas.csv + personas/<핸들>.md

원본 열은 그대로 두고 오른쪽에 자동 생성용 열을 덧붙인다.
사용: python build.py
"""

from __future__ import annotations

import csv
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SRC = ROOT / "member-personas.source.csv"

# ── 1. 시간대 슬롯 (KST) ──────────────────────────────────────────────
SLOTS = [  # 코드, 이름, 시작 시각이 이 범위면 해당
    ("S1", "출근길", 7 * 60, 9 * 60 - 1),
    ("S2", "오전", 9 * 60, 11 * 60 + 59),
    ("S3", "점심", 12 * 60, 14 * 60 + 59),
    ("S4", "오후·교대 후", 15 * 60, 17 * 60 + 59),
    ("S5", "퇴근·저녁", 18 * 60, 20 * 60 - 1),
    ("S6", "밤", 20 * 60, 20 * 60 + 59),
    ("S7", "늦은 밤", 21 * 60, 23 * 60 + 59),
]

# ── 2. 요일 패턴 → cron 요일 (0=일) ──────────────────────────────────
DAYS = {
    "평일": ("D1", "1-5", "0,6"),  # 활동일, 쉬는 날
    "근무일": ("D2", "2-6", "0,1"),  # 서비스직: 화~토 근무, 일·월 휴무
    "매일": ("D3", "0-6", ""),
    "주말": ("D4", "0,6", "1-5"),
}

# ── 3. 활동 유형 (SNS_이용_스타일) ──────────────────────────────────
# 주간 게시, 이미지 비율, 장수, 글 길이, 하루 댓글, 하루 좋아요, 답댓글 확률
TYPES = {
    "RECORDER": dict(
        name="사진 기록형",
        searches_day=1,
        posts_week=4.0,
        image_ratio=1.0,
        images="1-4",
        length="짧게(1~2문장, 사진 설명)",
        comments_day=1,
        likes_day=6,
        reply_back=0.5,
    ),
    "DAILY": dict(
        name="일상 공유형",
        searches_day=2,
        posts_week=5.0,
        image_ratio=0.6,
        images="1-2",
        length="짧게(1~3문장)",
        comments_day=2,
        likes_day=8,
        reply_back=0.6,
    ),
    "WEEKENDER": dict(
        name="주말 몰아쓰기형",
        searches_day=2,
        posts_week=3.0,
        image_ratio=0.9,
        images="2-6",
        length="중간(3~5문장, 한 주 정리)",
        comments_day=1,
        likes_day=5,
        reply_back=0.5,
    ),
    "CURATOR": dict(
        name="저장·후기형",
        searches_day=4,
        posts_week=1.5,
        image_ratio=0.7,
        images="1-3",
        length="길게(4~8문장 후기)",
        comments_day=1,
        likes_day=12,
        reply_back=0.4,
    ),
    "TALKER": dict(
        name="댓글 대화형",
        searches_day=2,
        posts_week=2.0,
        image_ratio=0.5,
        images="1",
        length="짧게(1~2문장, 질문형)",
        comments_day=5,
        likes_day=7,
        reply_back=0.9,
    ),
    "PET_DIARY": dict(
        name="반려동물 일지형",
        searches_day=1,
        posts_week=6.0,
        image_ratio=1.0,
        images="1-3",
        length="짧게(장면 하나)",
        comments_day=2,
        likes_day=8,
        reply_back=0.7,
    ),
}
STYLE_TO_TYPE = {
    "사진 위주 기록형": "RECORDER",
    "짧은 일상 공유형": "DAILY",
    "주말에 몰아서 기록": "WEEKENDER",
    "저장 후 가끔 후기 작성": "CURATOR",
    "댓글로 대화하는 편": "TALKER",
    # 반려동물 계정(보호자)
    "저녁 산책 사진 일지": "PET_DIARY",
    "아침 식탁과 산책 기록": "PET_DIARY",
    "저녁 고양이 관찰 노트": "PET_DIARY",
    "저녁 산책 후 짧은 기록": "PET_DIARY",
    "밤 실내 놀이 사진": "PET_DIARY",
    "저녁의 낮은 시선": "PET_DIARY",
    # 동물 애호가(반려동물 없음)
    "점심시간 동물 스케치": "RECORDER",
    "저녁에 읽고 남기는 독서 기록": "CURATOR",
    "주말 아침 동네 관찰": "WEEKENDER",
    "퇴근 무렵의 동물 이야기": "TALKER",
    "반려동물 일지형": "PET_DIARY",
}

# ── 4. 말투 톤 ─────────────────────────────────────────────────────
TONES = [  # 코드, 이름, 말투에 이 단어가 있으면
    ("T01", "조건 비교형", "바꿔 본 조건"),
    ("T02", "감각 묘사형", "감각어"),
    ("T03", "다정한 질문형", "질문은 한 번에 하나씩"),
    ("T04", "느긋한 이모지형", "이모지 하나로"),
    ("T05", "담백형", "이모지는 드물다"),
    ("T06", "경쾌한 질문형", "질문도 거리낌"),
    ("T07", "일기형", "일기체"),
    ("T08", "농담형", "ㅋㅋ"),
    ("T09", "수치·순서형", "순서와 수치"),
    ("T10", "디테일 관찰형", "디테일부터"),
]


def tone_of(speech: str) -> tuple[str, str]:
    for code, name, key in TONES:
        if key in speech:
            return code, name
    return "T11", "개별(반려동물 계정)"


def tone_params(speech: str) -> dict:
    emoji = 0.3 if "이모지 하나" in speech else 0.02 if "드물다" in speech else 0.1
    laugh = 0.3 if "ㅋㅋ" in speech else 0.0
    question = 0.4 if "질문은 한 번에" in speech else 0.5 if "거리낌" in speech else 0.15
    if "합니다체" in speech:
        form = "합니다체"
    elif "일기체" in speech:
        form = "본문 일기체 / 댓글 존댓말"
    elif "해요체" in speech:
        form = "해요체"
    else:
        form = "존댓말"
    return dict(emoji_rate=emoji, laugh_rate=laugh, question_rate=question, formality=form)


def minutes(hhmm: str) -> int:
    h, m = hhmm.split(":")
    return int(h) * 60 + int(m)


def fmt(mins: int) -> str:
    return f"{mins // 60:02d}:{mins % 60:02d}"


def slot_of(start: int) -> tuple[str, str]:
    for code, name, lo, hi in SLOTS:
        if lo <= start <= hi:
            return code, name
    return "S0", "기타"


def life_stage(age: int, job: str) -> str:
    if "학생" in job or "대학원" in job:
        return "학생"
    if age < 30:
        return "20대 직장인"
    if age < 40:
        return "30대 직장인"
    if age < 50:
        return "40대 직장인"
    return "50대 직장인"


def interest_cluster(main: str) -> str:
    if any(k in main for k in ("반려", "동물")):
        return "PET"
    return {
        "그림·일러스트": "ART",
        "사진": "PHOTO",
        "자연·새·꽃": "NATURE",
        "책·글쓰기": "BOOK",
        "음악": "MUSIC",
        "영화·애니": "FILM",
        "게임·인디 개발": "GAME",
        "요리·맛집": "FOOD",
        "커피·카페": "CAFE",
        "공예": "CRAFT",
        "운동": "FITNESS",
        "IT·개발": "TECH",
        "여행": "TRAVEL",
        "스포츠 관람": "SPORTS",
        "패션": "FASHION",
        "일상": "DAILY",
        "커피·홈카페": "CAFE",
        "도예": "CRAFT",
        "집밥·요리": "FOOD",
        "필름 사진": "PHOTO",
        "식물 가꾸기": "PLANT",
        "독서": "BOOK",
        "자전거": "BIKE",
        "러닝": "RUN",
        "음악·음반": "MUSIC",
        "동네 산책": "WALK",
    }.get(main, "ETC")


def cron_window(start: int, end: int, dow: str) -> str:
    """활동창을 덮는 cron(실행기는 이 창 안에서 무작위 시각을 고른다)."""
    hours = sorted({h for h in range(start // 60, (end - 1) // 60 + 1)})
    return (
        f"*/10 {hours[0]}-{hours[-1]} * * {dow}" if len(hours) > 1 else f"*/10 {hours[0]} * * {dow}"
    )


def build_row(i: int, r: dict) -> dict:
    a, b = re.split(r"[–-]", r["주_이용시간_KST"])
    start, end = minutes(a), minutes(b)
    slot, slot_name = slot_of(start)
    day_code, dow, off_dow = DAYS[r["주_이용일"]]
    ptype = STYLE_TO_TYPE[r["SNS_이용_스타일"]]
    t = TYPES[ptype]
    tone, tone_name = tone_of(r["말투"])
    if r.get("데이터_말투톤"):
        tone = r["데이터_말투톤"]
        tone_name = next((n for c, n, _ in TONES if c == tone), tone_name)
    tp = tone_params(r["말투"])
    if r.get("반말") == "Y":
        tp["formality"] = "반말"

    def num(key, default):
        v = r.get(key)
        return float(v) if v not in (None, "") else default

    age = int(r["나이_만"])
    pet = r["반려동물_관계"] or "없음"

    # 게시하는 날과 시간: 주말 몰아쓰기형은 평일엔 둘러보기만 하고 주말 낮에 게시
    if ptype == "WEEKENDER":
        post_dow, post_window = "0,6", "10:00–16:00"
        browse = f"{r['주_이용일']} {fmt(start)}–{fmt(end)} 둘러보기·좋아요"
    else:
        post_dow, post_window = dow, f"{fmt(start)}–{fmt(end)}"
        browse = "게시 창과 같음"

    # 쉬는 날 활동: 평소 창보다 늦게, 덜 활동
    if off_dow:
        off_start = max(start + 90, 10 * 60) if start < 12 * 60 else start
        off_window = f"{fmt(off_start)}–{fmt(min(off_start + (end - start) + 60, 23 * 60 + 30))}"
        off_mult = 0.3 if ptype != "WEEKENDER" else 1.0  # 댓글·좋아요
        off_post = 0.8 if ptype != "WEEKENDER" else 0.0  # 게시(주말형은 이미 주말에 게시)
    else:
        off_window, off_mult, off_post = "", 0.0, 0.0

    return {
        **r,
        "persona_id": f"P{i:06d}",
        "생활단계": life_stage(age, r["직업"]),
        "관심사_클러스터": interest_cluster(r["주_관심사"]),
        "반려_구분": pet,
        "슬롯": slot,
        "슬롯_이름": slot_name,
        "요일_패턴": day_code,
        "활동_요일_cron": dow,
        "활동창": f"{fmt(start)}–{fmt(end)}",
        "실행_cron": cron_window(start, end, dow),
        "게시_요일_cron": post_dow,
        "게시_창": post_window,
        "둘러보기": browse,
        "쉬는날_요일_cron": off_dow,
        "쉬는날_창": off_window,
        "쉬는날_활동배율": off_mult,
        "쉬는날_게시배율": off_post,
        "활동_유형": ptype,
        "활동_유형_이름": t["name"],
        "주간_게시수": num("주간_게시수", t["posts_week"]),
        "이미지_비율": t["image_ratio"],
        "이미지_장수": t["images"],
        "글_길이": f"약 {int(num('글자수_목표', 0))}자 ({t['length'].split('(')[0]})"
        if r.get("글자수_목표")
        else t["length"],
        "하루_댓글수": t["comments_day"],
        "하루_좋아요수": t["likes_day"],
        "답댓글_확률": t["reply_back"],
        "하루_검색수": t["searches_day"],
        "말투_톤": tone,
        "말투_톤_이름": tone_name,
        "문체": tp["formality"],
        "이모지_확률": num("이모지_확률", tp["emoji_rate"]),
        "웃음표현_확률": num("웃음표현_확률", tp["laugh_rate"]),
        "질문_확률": num("질문_확률", tp["question_rate"]),
        "결석_확률": 0.15,  # 활동일인데 그냥 안 들어오는 날
        "시각_흔들기_분": 10,  # 활동창 경계 ± 무작위
        "반응_대상": "같은 주 관심사 50% · 같은 보조 관심사 25% · 무작위 25%",
    }


def persona_md(p: dict) -> str:
    pet_block = ""
    if p["반려_구분"] == "보호자":
        pet_block = (
            f"\n## 반려동물\n\n- 이름: {p['반려동물_이름']} ({p['종']})\n- 외형: {p['개체_외형']}\n"
            f"- 게시물의 주인공은 {p['반려동물_이름']}. 같은 외형을 일관되게 유지한다.\n"
        )
    elif p["반려_구분"] == "애호가":
        pet_block = "\n## 반려동물\n\n- 같이 사는 동물 없음. 자기 반려 경험처럼 쓰지 않는다.\n"
    extra = ""
    if p.get("팔로워_규모"):
        extra = (
            f"\n- 해시태그 평균 {p['해시태그_수']}개 · 동영상 비율 {float(p['동영상_비율']):.0%}"
            f"\n- 팔로워 규모: {p['팔로워_규모']} · 게시 빈도 등급: {p['게시_빈도등급']}"
        )
    off = (
        f"- 쉬는 날(cron 요일 `{p['쉬는날_요일_cron']}`): {p['쉬는날_창']}, 반응 ×{p['쉬는날_활동배율']} · 게시 ×{p['쉬는날_게시배율']}\n"
        if p["쉬는날_요일_cron"]
        else ""
    )
    return f"""# {p["닉네임"]} (@{p["핸들"]}) · {p["persona_id"]}

> {p["기존_자기소개"]}

## 사람

- {p["나이_만"]}세 · {p["직업"]} · {p["생활단계"]}
- 성격: {p["성격"]}
- 관심사: {p["주_관심사"]} (주) · {p["보조_관심사"]} (보조) — 클러스터 `{p["관심사_클러스터"]}`
- 자주 다루는 소재: {p["자주_다루는_소재"]}
{pet_block}
## 말투 — {p["말투_톤"]} {p["말투_톤_이름"]}

- {p["말투"]}
- 문체: {p["문체"]}
- 이모지 {p["이모지_확률"]:.0%} · 웃음 표현 {p["웃음표현_확률"]:.0%} · 질문으로 끝내기 {p["질문_확률"]:.0%}

## 활동 — {p["활동_유형"]} {p["활동_유형_이름"]}

- 활동일: {p["주_이용일"]} (cron 요일 `{p["활동_요일_cron"]}`), 활동창 {p["활동창"]} KST ({p["슬롯"]} {p["슬롯_이름"]})
- 게시: 주 {p["주간_게시수"]}회, 요일 `{p["게시_요일_cron"]}` {p["게시_창"]}
- 둘러보기: {p["둘러보기"]}
{off}- 결석 확률 {p["결석_확률"]:.0%}, 시각 ±{p["시각_흔들기_분"]}분 흔들기

## 게시글

- 습관: {p["게시글_작성_습관"]}{extra}
- 길이: {p["글_길이"]}
- 이미지: {p["이미지_비율"]:.0%} 확률, {p["이미지_장수"]}장

## 댓글·반응

- 습관: {p["댓글_작성_습관"]}
- 하루 댓글 {p["하루_댓글수"]}개 · 좋아요 {p["하루_좋아요수"]}개 · 검색 {p["하루_검색수"]}회 · 내 글 댓글에 답할 확률 {p["답댓글_확률"]:.0%}
- 반응 대상: {p["반응_대상"]}

## 지킬 것

- 실존 인물·브랜드를 사칭하거나 특정 개인을 언급하지 않는다.
- 선정적·혐오·정치 논쟁·광고성 글을 쓰지 않는다.
- 같은 문장 반복 금지. 최근 내 글 5개와 소재·첫 문장이 겹치지 않게 한다.
- 실존 장소 방문 인증, 사고·병원 같은 확인할 수 없는 사건을 지어내지 않는다.
"""


def main() -> None:
    import sys

    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    no_md = "--no-md" in sys.argv
    src = ROOT / args[0] if args else SRC
    out_csv = ROOT / (args[1] if len(args) > 1 else "personas.csv")
    md_dir = ROOT / (args[2] if len(args) > 2 else "personas")
    with src.open(encoding="utf-8-sig") as f:
        rows = [r for r in csv.DictReader(f) if r.get("핸들")]
    out = [build_row(i, r) for i, r in enumerate(rows, 1)]
    with out_csv.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(out[0].keys()))
        w.writeheader()
        w.writerows(out)
    if no_md:
        print(f"{len(out)}명 → {out_csv.name} (md 생략)")
        return
    md_dir.mkdir(exist_ok=True)
    for p in out:
        (md_dir / f"{p['핸들']}.md").write_text(persona_md(p), encoding="utf-8")
    print(f"{len(out)}명 → {out_csv.name}, {md_dir.name}/*.md")


if __name__ == "__main__":
    main()
