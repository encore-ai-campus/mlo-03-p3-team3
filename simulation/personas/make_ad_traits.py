"""페르소나마다 광고를 대하는 성향과, 광고주 역할을 맡을 회원을 정해 ad_traits.csv로 만든다.

    python3 make_ad_traits.py

비율은 모두 가정값이다. 이 값으로 나온 클릭률을 실제 이용자의 클릭률로 쓰면 안 된다.
페르소나가 같으면 항상 같은 결과가 나온다. 값을 바꾸려면 CSV를 고치지 않고 이 파일을 고쳐 다시 만든다.
"""

import csv
import random
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
# 성향: 관심 있는 광고를 누르는 비율, 관심 없는 광고를 누르는 비율, 숨기기, 좋아요, 댓글, 저장, 머무는 시간의 배수
TRAITS = {
    "둘러보는 편": (0.06, 0.018, 0.003, 0.025, 0.006, 0.012, 1.2),
    "필요할 때만": (0.03, 0.004, 0.005, 0.006, 0.002, 0.004, 0.8),
    "그냥 지나침": (0.008, 0.002, 0.004, 0.001, 0.0, 0.0, 0.45),
    "광고를 싫어함": (0.002, 0.0005, 0.06, 0.0, 0.0, 0.0, 0.3),
}
BASE = dict(zip(TRAITS, (20, 45, 25, 10), strict=True))
# 저장하며 둘러보는 사람은 광고도 더 보고, 수다가 목적인 사람은 덜 본다.
BY_TYPE = {
    "CURATOR": (1.5, 1.1, 0.8, 0.7),
    "TALKER": (0.7, 0.9, 1.3, 1.2),
    "PET_DIARY": (1.2, 1.1, 0.9, 0.8),
}
BY_CHARACTER = {
    "독립적이고 신중함": (0.7, 1.1, 1.0, 1.4),
    "느긋하고 정이 많음": (1.2, 1.0, 1.0, 0.6),
    "사교적이고 배려심 있음": (1.3, 1.0, 0.9, 0.6),
    "장난기 있고 낙천적": (1.3, 0.9, 1.0, 0.8),
    "장난기 있고 살뜰함": (1.4, 1.2, 0.7, 0.6),
    "솔직하고 도전적": (1.0, 0.9, 0.9, 1.6),
}
# 광고주 역할. 직업에 맞는 업종 하나씩, 앞 번호의 회원이 맡아 적은 인원으로 켜도 들어 있다.
TRADES = {
    "제과사": ("수제 디저트", "FOOD"),
    "피아노 강사": ("취미 피아노 레슨", "MUSIC"),
    "프리랜서 일러스트레이터": ("주문 그림과 엽서", "ART"),
    "카페 오픈 매니저": ("동네 카페", "CAFE"),
    "꽃시장 판매원": ("꽃다발과 화분", "PLANT"),
    "온라인 상점 운영자": ("손뜨개 소품", "CRAFT"),
    "의류 MD": ("겨울 옷", "FASHION"),
    "게임 클라이언트 개발자": ("혼자 만든 게임", "GAME"),
}
FIELDS = (
    "persona_id", "광고_성향", "관심_클릭", "무관심_클릭", "숨기기", "좋아요", "댓글", "저장", "머무는_배수", "광고주_업종", "업종_클러스터",
)  # fmt: skip


def traits(p: dict) -> dict:
    ones = (1, 1, 1, 1)
    weights = [
        base * a * b
        for base, a, b in zip(
            BASE.values(),
            BY_TYPE.get(p["활동_유형"], ones),
            BY_CHARACTER.get(p["성격"], ones),
            strict=True,
        )
    ]
    name = random.Random(f"ad-{p['persona_id']}").choices(list(TRAITS), weights)[0]
    return dict(zip(FIELDS, (p["persona_id"], name, *TRAITS[name], "", ""), strict=True))


def build(personas: list[dict]) -> list[dict]:
    out, taken = [], set()
    for p in personas:
        row = traits(p)
        if p["직업"] in TRADES and p["직업"] not in taken:
            taken.add(p["직업"])
            row["광고주_업종"], row["업종_클러스터"] = TRADES[p["직업"]]
        out.append(row)
    return out


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    with (HERE / "personas_v2.csv").open(encoding="utf-8-sig") as f:
        people = list(csv.DictReader(f))
    rows = build(people)
    with (HERE / "ad_traits.csv").open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, FIELDS)
        writer.writeheader()
        writer.writerows(rows)
    print(Counter(row["광고_성향"] for row in rows))
    for n, row in enumerate(rows):
        if row["광고주_업종"]:
            print(n + 1, people[n]["핸들"], people[n]["직업"], row["광고주_업종"])
