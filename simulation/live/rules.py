"""활동 규칙. MEASURED는 실제 데이터의 집계에서 계산한 값, ASSUMED는 우리가 정한 값이다.

분석에서 ASSUMED의 결과(재방문율, 팔로우 비율 등)를 실제 이용자의 특징으로 쓰면 안 된다.
"""

import json
import math
from pathlib import Path
from statistics import NormalDist

HERE = Path(__file__).resolve().parent
REDDIT = json.loads((HERE / "technology-2022.json").read_text(encoding="utf-8"))
LIKES = json.loads((HERE / "likes.json").read_text(encoding="utf-8"))


def spread(top10: float) -> float:
    """상위 10%가 전체의 top10만큼 차지하는 로그 정규 분포의 폭."""
    normal = NormalDist()
    return normal.inv_cdf(0.9) - normal.inv_cdf(1 - top10)


MEASURED = {
    # 댓글을 많이 쓰는 사람과 적게 쓰는 사람의 차이
    "person_spread": spread(REDDIT["person_month"]["comments"]["top10"]),
    # 댓글이 몇몇 글에 몰리는 정도
    "post_spread": spread(REDDIT["comments_per_post"]["top10"]),
    # 글이 올라온 지 몇 시간 안에 댓글이 얼마나 달리는지
    "comment_by_age": [(int(k[:-1]), v) for k, v in REDDIT["comment_share_within"].items()],
    # 좋아요가 몇몇 글에 몰리는 정도 (Bluesky 한국어 글). 댓글이 몰리는 글과는 거의 따로 움직인다
    "like_spread": spread(LIKES["by_group"]["korean_post"]["likes_per_post"]["top10"]),
}
ASSUMED = {
    "reply_share": 0.35,  # 댓글 중 남의 댓글에 다는 답글
    "follow": 0.05,  # 상세를 연 글의 작성자를 팔로우
    "save": 0.08,  # 상세를 연 글을 저장
    "follows_a_visit": 3,
    "comments_a_visit": 8,
    # 피드에 다시 나온 오래된 글에도 댓글이 달린다. 실측 곡선에는 노출이 줄어든 몫이 섞여 있어 그대로 쓰지 않는다
    "old_post": 0.3,
    "energy_limit": 6.0,  # 아주 활발한 사람도 평균의 여섯 배까지만
}


def freshness(hours: float) -> float:
    """글의 나이에 따른 시간당 댓글 정도. 처음 하루의 평균을 1로 둔다."""
    before, share = 0, 0.0
    day = dict(MEASURED["comment_by_age"])[24] / 24
    for until, total in MEASURED["comment_by_age"]:
        if hours < until:
            return (total - share) / (until - before) / day
        before, share = until, total
    return 0.002


def lognormal(rng, sigma: float) -> float:
    """평균이 1인 값."""
    return math.exp(rng.gauss(-sigma * sigma / 2, sigma))
