"""하루 방문 계획과 방문 한 번의 행동. 네트워크와 시계는 밖에서 받아, 시험과 운영이 같은 코드를 쓴다."""

from __future__ import annotations

import json
import math
import random
import re
import sys
from collections import Counter
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from urllib.parse import urlencode

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "live"), str(ROOT / "personas"), str(ROOT / "events")]
import cases  # noqa: E402
import explore  # noqa: E402
import memory  # noqa: E402
import plan_day  # noqa: E402
import rules  # noqa: E402
import words  # noqa: E402
from explore import new_id  # noqa: E402
from make_events import HABITS, SESSION_PREFIX  # noqa: E402

# 아래 비율은 실제 데이터가 쌓이기 전의 가정값이다.
EVENING, EVENING_SHARE = (18 * 60, 20 * 60 + 30), 0.15  # 원래 페르소나에는 18~20시가 비어 있다
# 쉬는 날에는 평소보다 많이, 하루 종일 나눠서 본다.
REST_SHARE, REST_VISITS = 1.3, (2, 5)
REST_DAY, REST_SPREAD = (10 * 60, 23 * 60 + 30), 0.5
VISIT_GAP = 30  # 분. 화면은 30분이 지나야 새 이용으로 센다
EMAIL_DOMAIN = "sim.tmi.invalid"  # 가상 회원을 DB에서 골라내는 표시. 실제로 있을 수 없는 주소다
MIN_VIEWS = 5  # 방문 한 번에 보는 최소 글 수
OPEN_RESULT = 0.6  # 검색 결과에서 글을 여는 비율
RETRY_SEARCH = 0.3  # 결과가 없을 때 다른 말로 다시 찾는 비율
REFINE = 0.15  # 검색한 뒤 탭이나 정렬을 바꾸는 비율. 가정값
NEXT_PAGE = 0.2  # 게시글 탭에서 두 번째 쪽까지 보는 비율. 가정값
REWRITE = 0.3  # 결과를 열지 않았을 때 검색어를 바꿔 다시 찾는 비율. 가정값
# 추가 행동의 비율은 모두 가정값이다.
UNDO_DISLIKE = 0.10
READ_DISLIKE = 0.003
UNDO_TOUCH = 0.02
DISLIKE = 0.02  # 넘긴 추천 글에 관심 없음을 누르는 비율. 가정값
LEAVE_TAB = 0.03  # 보던 중 다른 탭에 다녀오는 비율
BOOKMARK = {"CURATOR": 0.05}  # 상세를 연 글을 저장하는 비율
BOOKMARK_OTHER = 0.01
REPOST = 0.2  # 좋아요를 누른 글을 리포스트까지 하는 비율. likes.json의 리포스트 평균 ÷ 좋아요 평균
CARD_OPEN = 0.5  # 새 피드 카드에서도 읽으러 상세까지 가는 비율. 나머지는 피드에서 읽는다(가정값)
CUT = 120  # 목록이 주는 본문 길이. 넘으면 끝이 …로 잘린다
IDLE_MS = 60_000  # 화면은 입력이 없으면 60초까지만 센다
DETAIL_MS = 180_000
BATCH, SEND_SECONDS, SEND_TRIES = 20, 30, 3
BADGE_SECONDS = 30  # App.vue와 FeedView.vue의 주기
SCOPES = {"all": 65, "posts": 30, "tags": 5}
HOT_PULL = 1.25  # 요즘 뜨는 내 관심사의 글을 더 오래 보는 정도
AD_VIEW_MS = 1_000  # 화면은 광고가 끊기지 않고 1초 보이면 유효 노출로 센다
AD_SKIP = 0.35  # 광고를 거의 보지 않고 넘기는 비율. 오래 머무는 성향일수록 줄어든다
AD_SLIP = 0.002  # 잘못 누르는 비율
AD_HIDE_CAP = 0.5  # 반복 노출 때도 숨김 확률은 이 값을 넘지 않는다.
# 광고를 누르고 가서 광고주를 팔로우하거나 그 글에 좋아요를 누르는 비율
AD_FOLLOW, AD_LIKE = 0.12, 0.2
AD_WORN_OUT = 0.3  # 아무리 거듭 봐도 처음 볼 때의 이만큼은 본다
# 관심사 글에 좋아요·저장·댓글을 더 하는 배수. 가정값이고 광고와 같다.
INTEREST_PULL = 2
# 관심사 글인지 판단하는 낱말과, 준비한 글 중 그 비율(share). 검색어(SEARCH_TERMS)와 따로 둔다
TASTED = (
    "seen",
    "like",
    "bookmark",
    "comment",
)  # tastes.csv의 순서. 관심사 글과 그 밖의 글을 차례로 센다
# life(사람마다 다른 하루)를 켠 방문에서만 쓴다. 모두 가정값이다.
# 막 들어왔을 때는 평소의 1.15배(FRESH + WORN)로 반응하고, 오래 볼수록 0.5배에 가까워진다.
FRESH, WORN, WEARS_MIN = 0.65, 0.5, 40
RECOVER = 0.5  # 쉬고 오면 피로가 이만큼 남는다
FRIEND = 2.0  # 친한 사람의 글에 반응하는 배수
RELOAD = 0.5  # 쉬고 와서 피드를 새로 부르는 비율
HATED = 0.6  # 싫어하는 소재의 글을 보는 시간의 배수
SLOW_AFTER, SLOW_SECONDS = 300, 60  # 가려진 지 5분이 지난 탭은 브라우저가 1분에 한 번만 깨운다
INTERESTS = json.loads((ROOT / "live/interests.json").read_text(encoding="utf-8"))
# 글에 나온 관심사 낱말. 긴 낱말을 먼저 찾아 "운동화"를 "운동"으로 읽지 않고, 글자만 같은 말은 넘긴다.
LOOKALIKES = "그림자|무채색|직관적|직관성|활기차|그냥이|정도예|시도예|매달리기|드라마틱"
TAG_WORDS = sorted(
    {word for item in INTERESTS.values() for word in item["words"] if " " not in word},
    key=lambda word: (-len(word), word),
)
IN_TEXT = re.compile(f"{LOOKALIKES}|({'|'.join(map(re.escape, TAG_WORDS))})")


def poisson(rng: random.Random, expected: float) -> int:
    return plan_day.poisson(rng, expected)


def day_kind(p: dict, day: date, holidays: set[date]) -> str | None:
    """active(평소), rest(쉬는 날), None(안 들어옴). 월~금에 일하는 사람만 공휴일에 쉰다."""
    if day in holidays and p["활동_요일_cron"] == "1-5" and p["쉬는날_요일_cron"]:
        return "rest"
    if plan_day.in_cron_dow(p["활동_요일_cron"], day):
        return "active"
    return "rest" if plan_day.in_cron_dow(p["쉬는날_요일_cron"], day) else None


def member(p: dict) -> dict:
    """가입할 때 쓰는 값."""
    return {
        "email": f"{p['persona_id'].lower()}@{EMAIL_DOMAIN}",
        "handle": p["핸들"],
        "nickname": p["닉네임"],
    }


def social_day(p: dict, day: date, seed: int, visits: int, level: float) -> list[dict]:
    """방문마다 쓸 글과 댓글의 수. level은 페르소나의 원래 활동량에 곱하는 값이다."""
    # 활발한 정도는 사람마다 정해져 있어 날이 바뀌어도 같다.
    energy = rules.lognormal(
        random.Random(f"energy-{seed}-{p['persona_id']}"), rules.MEASURED["person_spread"]
    )
    energy = level * min(energy, rules.ASSUMED["energy_limit"])
    rng = random.Random(f"social-{seed}-{day}-{p['persona_id']}")
    comments = float(p.get("하루_댓글수") or 0) * energy / visits
    posts = min(float(p.get("주간_게시수") or 0) / 7 * level, 3) / visits
    return [
        {
            "comments": min(comments, rules.ASSUMED["comments_a_visit"]),
            "post": rng.random() < posts,
            "answer": float(p.get("답댓글_확률") or 0),
            "topic": p.get("자주_다루는_소재") or "일상",
            "casual": p.get("반말") == "Y",
        }
        for _ in range(visits)
    ]


def plan(
    personas: list[dict],
    day: date,
    holidays: set[date],
    seed: int,
    joined: int = 0,
    stay: float = 0,
    social: float = 0,
) -> list[dict]:
    """personas의 순서가 곧 회원 번호다. joined번째부터는 오늘 처음 가입하므로 빠지지 않는다.

    stay는 원래 쉬거나 빠질 회원이 그래도 들어오는 비율, social은 글·댓글 활동량이다. 둘 다 0이면
    글을 보고 좋아요만 누른다. 같은 설정이면 같은 계획이 나온다.
    """
    midnight = datetime(day.year, day.month, day.day, tzinfo=plan_day.KST).timestamp()
    out = []
    for account, p in enumerate(personas):
        rng = random.Random(f"live-{seed}-{day}-{p['persona_id']}")
        kind = day_kind(p, day, holidays)
        absent = rng.random() < float(p["결석_확률"])
        if account >= joined:
            kind = kind or "active"
        elif kind is None or absent:
            if random.Random(f"stay-{seed}-{day}-{p['persona_id']}").random() >= stay:
                continue
            kind = kind or "rest"
        rest = kind == "rest"
        share = REST_SHARE if rest else 1.0
        window = plan_day.window(p["활동창"] if kind == "active" else p["쉬는날_창"] or p["활동창"])
        habit = HABITS[p["활동_유형"]]
        views = max(MIN_VIEWS, round(rng.gauss(habit.views, habit.views * 0.35) * share))
        starts: list[int] = []
        wanted = min(rng.randint(*(REST_VISITS if rest else (1, 4))), views // MIN_VIEWS)
        for minute in plan_day.pick_times(rng, window, wanted, int(p["시각_흔들기_분"])):
            if rest and rng.random() < REST_SPREAD:
                minute = rng.randint(*REST_DAY)
            elif rng.random() < EVENING_SHARE:
                minute = rng.randint(*EVENING)
            if all(abs(minute - other) >= VISIT_GAP for other in starts):
                starts.append(minute)
        starts.sort()
        queries = [
            plan_day.search_query(rng, p)
            for _ in range(poisson(rng, float(p.get("하루_검색수") or 0) * share))
        ]
        device = rng.choices(("mobile", "desktop"), (8, 2))[0]
        doing = social_day(p, day, seed, len(starts), social) if social and starts else []
        for n, minute in enumerate(starts):
            out.append(
                {
                    "id": f"{day:%m%d}-{p['persona_id']}-{n + 1}",
                    "account": account,
                    "member": member(p),
                    "join": account >= joined and n == 0,
                    "start": midnight + minute * 60 + rng.randrange(60),
                    "type": p["활동_유형"],
                    "interest": p["관심사_클러스터"],
                    "device": device,
                    "tab": rng.choices(("recommended", "latest", "following"), (6, 2, 2))[0],
                    "views": views // len(starts) + (n < views % len(starts)),
                    "queries": queries[n :: len(starts)],
                }
                | ({"social": doing[n]} if doing else {})
            )
    return sorted(out, key=lambda visit: (visit["start"], visit["id"]))


AD_KEYS = ("관심_클릭", "무관심_클릭", "숨기기", "좋아요", "댓글", "저장", "머무는_배수")


def add_ads(visits: list[dict], personas: list[dict], traits: list[dict]) -> list[dict]:
    """방문마다 광고를 대하는 성향을 붙인다. 광고주 역할은 그날 첫 방문에만 홍보를 본다."""
    by_id, done = {row["persona_id"]: row for row in traits}, set()
    for visit in visits:
        row = by_id[personas[visit["account"]]["persona_id"]]
        visit["ads"] = {key: row[key] for key in AD_KEYS}
        if row["광고주_업종"] and visit["account"] not in done and visit.get("social"):
            done.add(visit["account"])
            visit["trade"] = row["광고주_업종"]
    return visits


def wear(effects: dict, creative: int) -> float:
    """그날 한 번 더 볼 때마다 덜 보게 되는 정도. 소재마다 정해져 있고 일부만 빨리 질린다."""
    tired = effects.get("tired")
    if not tired:
        return 0.0
    fast = random.Random(f"wear-{creative}").random() < tired["share"]
    return tired["fast" if fast else "slow"]


def when(text: str) -> datetime:
    return datetime.fromisoformat(text)


def content_type(post: dict) -> str:
    """화면의 composables/exposure.js와 같은 규칙."""
    kinds = [m["kind"] for m in post.get("media") or []] + [post.get("thumbnail_kind")]
    return next((kind for kind in ("video", "image") if kind in kinds), "text")


def with_content_tags(body: dict) -> dict:
    """제목과 본문에 나온 관심사 낱말을 나온 순서대로 태그로도 단다. 태그는 다섯 개까지다."""
    tags = body.get("tags") or []
    found = [hit[1] for hit in IN_TEXT.finditer(f"{body['title']} {body['content']}") if hit[1]]
    more = [word for word in found if not any(word in tag for tag in tags)]
    return body | {"tags": list(dict.fromkeys([*tags, *more]))[:5]}


class Visitor(explore.Explorer):
    """방문 한 번. client.call(이름, 방법, 주소, 본문)은 (상태, 내용)을 준다."""

    def __init__(self, visit: dict, client, clock, log) -> None:
        self.visit, self.client, self.clock, self.log = visit, client, clock, log
        self.rng = random.Random(f"visit-{visit['id']}")
        self.undo_rng = random.Random(f"undo-{visit['id']}")
        self.undone: set[int] = visit.get("undone", set())
        self.habit = HABITS[visit["type"]]
        self.words = plan_day.SEARCH_TERMS.get(visit["interest"], ())
        self.session = SESSION_PREFIX + new_id(self.rng)[8:]
        self.surface = f"home_{visit['tab']}"
        self.feed_request: str | None = None  # 지금 보는 추천 목록의 번호. 추천 탭에만 있다
        self.card = random.Random(f"card-{visit['id']}") if visit.get("card") else None
        self.links = False  # 서버가 상세 열람에서 이전 노출 번호를 받는지
        self.seen: Counter[int] = Counter()
        self.touched: set[tuple[str, int]] = set()
        self.waiting: list[dict] = []
        self.social = visit.get("social")
        self.hot = visit.get("hot", ())
        self.who = visit.get("who")  # 기억을 켰을 때만 있다
        self.ads = visit.get("ads")  # 광고를 대하는 성향. 없으면 광고를 요청하지 않는다
        self.seen_ads: Counter[int] = Counter()
        self.ad_effects = visit.get("ad_effects") or {}
        # 성과 표는 회원이 그날 몇 번째 본 것인지로 센다. 방문이 바뀌어도 이어서 센다.
        self.ads_today: Counter[int] = visit.get("ads_today", Counter())
        self.hidden_ads: set[int] = set()
        self.follows = self.comments = 0
        # 오래 머무는 방문은 그만큼 더 쓸 수 있다
        most = (visit.get("social") or {}).get("most")
        self.most_comments = most or rules.ASSUMED["comments_a_visit"]
        self.tries = 0
        self.send_at = clock.now() + timedelta(seconds=SEND_SECONDS)
        self.badges_at: datetime | None = (
            None  # 다음에 새 글과 알림을 확인할 때. None이면 하지 않는다
        )
        self.newest: int | None = None  # 피드 맨 위의 글
        self.quiet = visit.get("quiet", ())  # 이 회원들의 글에는 좋아요와 댓글을 달지 않는다
        self.can = visit.get("can", ())  # 서비스에 있는 기능(features.py)
        # 관심사에 따라 반응을 달리할 때만 있다. 난수는 더 쓰지 않는다
        self.taste = INTERESTS.get(visit["interest"]) if visit.get("taste") else None
        self.tasted: Counter[tuple[str, bool]] = Counter()
        self.hidden: datetime | None = None  # 화면을 가린 때. 쉬는 동안에만 있다
        self.worn = 0.0  # 지금까지 쉬지 않고 본 시간(분). 쉬면 줄어든다
        self.life = visit.get("life")
        self.more = random.Random(f"more-{visit['id']}")  # explore.py가 쓰는 난수
        self.latest_alerts: dict | None = None  # 마지막으로 받은 알림
        self.home_tags: list[str] = []
        self.buzzed: set = set()  # 갈지 정한 몰림
        self.away = False  # 피드 밖의 목록에서 글을 여는 중인지
        if self.life:
            self.set_life(self.life)
        # look을 켰을 때 오래 볼 글을 가리는 낱말. 비어 있으면 전처럼 self.words로 가린다
        self.loved = []
        if visit.get("look") and self.life:
            self.loved = [
                word
                for name, by in self.life["pull"].items() if by > 1
                for word in INTERESTS[name]["words"]
            ]  # fmt: skip
        elif visit.get("look") and self.taste:
            self.loved = self.taste["words"]

    def set_life(self, life: dict) -> None:
        self.habit = self.habit._replace(
            seconds=self.habit.seconds * life["speed"],
            like=min(0.9, self.habit.like * life["like"]),
            detail=min(0.9, self.habit.detail * life["detail"]),
        )
        self.stints = [list(each) for each in life["stints"]]
        pull = life["pull"]
        self.words = [
            word for name, by in pull.items() if by > 1 for word in plan_day.SEARCH_TERMS[name]
        ]
        self.hated = [
            word for name, by in pull.items() if by < 1 for word in INTERESTS[name]["words"]
        ]
        # 나머지 글의 배수를 낮춰 전체 평균을 1로 맞춘다.
        share = sum(INTERESTS[name]["share"] for name in pull)
        taken = sum(INTERESTS[name]["share"] * by for name, by in pull.items())
        self.plain = max(0.0, 1 - taken) / (1 - share)

    # ---- 시간과 전송 ----

    def wait(self, ms: float) -> None:
        """머무는 동안에도 화면처럼 30초마다 보낸다."""
        until = self.clock.now() + timedelta(milliseconds=ms)
        while (now := self.clock.now()) < until:
            due = min(self.send_at, self.badges_at or self.send_at)
            self.clock.sleep((min(until, max(due, now)) - now).total_seconds())
            if self.badges_at and self.clock.now() >= self.badges_at:
                self.badges()
            if self.clock.now() >= self.send_at:
                self.flush()
                if self.clock.now() >= until:
                    break

    def badges(self) -> None:
        """화면이 처음 열릴 때와 30초마다 하는 확인. 읽지 않은 메시지와 알림, 피드의 새 글 수를 묻는다."""
        now = self.clock.now()
        slow = self.hidden and now - self.hidden >= timedelta(seconds=SLOW_AFTER)
        self.badges_at = now + timedelta(seconds=SLOW_SECONDS if slow else BADGE_SECONDS)
        self.get("badge_rooms", "/api/rooms")
        self.latest_alerts = self.get("badge_alerts", "/api/me/notifications")
        # 추천은 최신순이 아니라서 화면도 새 글 수를 묻지 않는다.
        if self.newest and self.visit["tab"] != "recommended":
            self.get(
                "badge_feed", "/api/feed/new-count", tab=self.visit["tab"], since_id=self.newest
            )

    def rest(self, until: datetime) -> None:
        """화면을 가리고 다른 일을 한다. 화면은 가려질 때 남은 기록을 보내고 30초 확인은 멈추지 않는다.

        휴대폰은 가려진 화면을 재우므로 돌아왔을 때 한 번에 확인한다.
        """
        asleep = self.badges_at and self.visit["device"] == "mobile"
        self.flush()
        self.hidden = self.clock.now()
        if asleep:
            self.badges_at = None
        # 앞에서 늦어졌어도 자리는 1분은 비운다.
        self.wait(max(60_000, (until - self.hidden).total_seconds() * 1000))
        self.hidden = None
        self.worn *= RECOVER
        if asleep:
            self.badges()

    def emit(self, kind: str, payload: dict) -> str:
        now, event_id = self.clock.now(), new_id(self.rng)
        self.waiting.append(
            {
                "event_id": event_id,
                "event_type": kind,
                "occurred_at": now.isoformat(timespec="milliseconds"),
                "payload": payload,
            }
        )
        if len(self.waiting) >= BATCH:
            self.flush()
        return event_id

    def flush(self) -> None:
        self.send_at = self.clock.now() + timedelta(seconds=SEND_SECONDS)
        while self.waiting:
            batch = self.waiting[:BATCH]
            status, answer = self.post_events(batch)
            if status == 202:
                self.log.events(self.visit, batch, answer)
            else:
                # 4xx는 다시 보내도 같다. 서버 오류면 같은 event_id로 다음 차례에 다시 보낸다.
                self.tries += 1
                if (status == 0 or status >= 500) and self.tries < SEND_TRIES:
                    return
                self.log.lost(self.visit, batch, status)
            self.tries = 0
            del self.waiting[: len(batch)]

    def post_events(self, batch: list[dict]) -> tuple[int, dict | None]:
        return self.client.call(
            "events",
            "POST",
            "/api/events",
            {
                "session_id": self.session,
                "sent_at": self.clock.now().isoformat(),
                "device": self.visit["device"],
                "events": batch,
            },
        )

    def get(self, name: str, path: str, **params) -> dict | None:
        query = urlencode({k: v for k, v in params.items() if v is not None})
        status, body = self.client.call(name, "GET", path + (f"?{query}" if query else ""))
        return body if status == 200 else None

    # ---- 행동 ----

    def run(self) -> None:
        views, searches = self.visit["views"], list(self.visit["queries"])
        if self.visit["join"]:
            self.wait(self.rng.randrange(20_000, 60_000))  # 가입 양식을 적는 시간
        if self.visit.get("badges"):
            self.badges()
        until = self.clock.now()  # 지금 묶음을 마칠 때
        if self.life:
            until += timedelta(seconds=self.stints[0][0])
            self.open_home()
            self.see_alerts()
            self.set_up_profile()
            self.wander()
        if self.social:
            self.answer_comments()
            if self.social["post"]:
                self.write_post()
        if self.visit.get("case"):
            self.post_case(self.visit["case"])
        for wanted in self.visit.get("reports", ()):
            self.report(wanted)
        if self.visit.get("trade"):
            self.promote()
        for handle in self.visit.get("unfollow", ()):
            self.unfollow(handle)
        # 검색은 피드를 보는 사이사이에 한다.
        turns = sorted(self.rng.randrange(1, views + 1) for _ in searches)
        cursor, items, position, slots = None, [], 0, {}
        top = True  # 맨 위부터 부르는 차례인지. 끝까지 봤는데 다음 쪽이 없으면 False다
        # 하루를 정해 둔 사람은 글 수가 아니라 시간으로 끝낸다. 글 수는 끝없이 도는 것만 막는다.
        most = views * 3 if self.life else views
        while position < most:
            if self.life and self.join_buzz():
                items, cursor, top = [], None, True  # 보던 탭으로 돌아오면 화면이 새로 부른다
            if not items:
                if not (top or cursor) and self.surface == "home_following":
                    self.to_recommended()  # 팔로우한 사람의 글을 다 봤으면 추천 탭으로 옮긴다
                # 광고를 받는 순간 노출 수와 예산이 쓰인다. 켰을 때만 요청한다.
                page = self.get(
                    "feed", "/api/feed", tab=self.visit["tab"], cursor=cursor,
                    ads="true" if self.ads else None,
                )  # fmt: skip
                items, top = list(page["items"]) if page else [], False
                self.feed_request = page.get("feed_request_id") if page else None
                self.links = page is not None and "feed_request_id" in page
                if items and not cursor:
                    self.newest = items[0]["id"]
                slots = self.place_ads(page)
                cursor = page["next_cursor"] if page else None
                if not items and self.surface == "home_following" and not position:
                    # 팔로우한 사람이 없으면 추천 탭으로 옮겨 본다.
                    self.to_recommended()
                    top = True
                    continue
                if not items:
                    break
            position += 1
            post = items.pop(0)
            searching = position in turns
            more = items or cursor or self.life or self.surface == "home_following"
            pausing = bool(self.life) and self.clock.now() >= until
            last = position == most or not more or pausing and len(self.stints) == 1
            leave = "navigate" if searching else "hidden" if last or pausing else "scroll"
            began = self.clock.now()
            self.look(post, position, leave)
            self.worn += (self.clock.now() - began).total_seconds() / 60
            if post["id"] in slots and not searching and not last and not pausing:
                self.wait(self.rng.randrange(100, 800))
                self.look_ad(slots.pop(post["id"]), position + 1)
            while turns and turns[0] == position:
                turns.pop(0)
                self.search(searches.pop(0))
            if last:
                break
            if pausing:
                until += timedelta(seconds=self.stints.pop(0)[1])
                self.rest(until)
                until += timedelta(seconds=self.stints[0][0])
                if self.rng.random() < RELOAD:
                    items, cursor, top = [], None, True
                continue
            self.wait(self.rng.randrange(100, 800))
        # 피드가 비었거나 일찍 끝나도 검색하려던 것은 한다. 팔로우한 사람이 없으면 여기로 온다.
        for query in searches:
            self.search(query)
        self.finish()

    def to_recommended(self) -> None:
        self.surface, self.visit["tab"] = "home_recommended", "recommended"

    def finish(self) -> None:
        """남은 기록을 모두 보낸다."""
        while self.waiting:
            self.flush()
            if self.waiting:
                self.clock.sleep(5)
        if self.taste:
            counts = (self.tasted[what, mine] for what in TASTED for mine in (True, False))
            self.log.row("tastes.csv", self.visit["id"], *counts)

    def fits(self, post: dict) -> bool:
        text = " ".join([post["title"], post.get("excerpt") or "", *post.get("tags", [])])
        return any(word in text for word in self.taste["words"])

    def interest(self, post: dict) -> float:
        """관심사 글이면 더, 아니면 덜 반응하는 배수. 평균은 1이라 전체 반응 수는 그대로다."""
        if self.life:
            tired = WORN + FRESH * math.exp(-self.worn / WEARS_MIN)
            text = " ".join([post["title"], post.get("excerpt") or "", *post.get("tags", [])])
            fits = [
                by for name, by in self.life["pull"].items()
                if any(word in text for word in INTERESTS[name]["words"])
            ]  # fmt: skip
            return tired * (max(fits) if fits else self.plain)
        if not self.taste:
            return 1.0
        share = self.taste["share"]
        return INTEREST_PULL if self.fits(post) else (1 - share * INTEREST_PULL) / (1 - share)

    def tally(self, what: str, post: dict) -> None:
        if self.taste:
            self.tasted[what, self.fits(post)] += 1

    def appeal(self, post: dict) -> tuple[float, bool]:
        """이 글을 얼마나 오래 볼지의 배수와, 내 관심사인지. 끌리는 정도는 글마다 모두에게 같다."""
        text = " ".join([post["title"], post.get("excerpt") or "", *post.get("tags", [])])
        loved = not post.get("ad") and self.loved or self.words
        mine = any(word in text for word in loved)
        read = max(1.0, len(text) / 13) + 3 * (content_type(post) != "text")
        pull = math.exp(random.Random(f"appeal-{post['id']}").gauss(0, 0.5))
        if any(word in text for word in self.hot):
            mine, pull = True, pull * HOT_PULL
        if not mine and self.life and any(word in text for word in self.hated):
            pull *= HATED
        return pull * min(1.6, max(0.6, math.sqrt(read / 6))) * (1.4 if mine else 1), mine

    def dwell(self, post: dict, scale: float, most: int) -> int:
        middle = self.habit.seconds * self.appeal(post)[0] * scale * 1000
        return int(min(most, max(500, middle * math.exp(self.rng.gauss(0, 0.8)))))

    def look(self, post: dict, position: int, leave: str) -> None:
        rng, habit = self.rng, self.habit
        skip = habit.skip * (0.5 if self.appeal(post)[1] else 1)
        buzz = bool(self.life) and explore.BUZZ.hot(self.clock.now(), post["id"])
        if buzz:
            skip = 0
        if rng.random() < skip:
            impression = new_id(rng)
            self.exposed(post, impression, self.surface, position, rng.randrange(80, 500), leave)
            if "not_interested" in self.can and self.surface == "home_recommended":
                if rng.random() < DISLIKE:
                    self.dislike(post, impression)
            return
        impression = new_id(rng)
        ms = self.dwell(post, 1, IDLE_MS)
        if buzz:
            ms = max(ms, int(self.more.uniform(*explore.BUZZ_LOOK) * 1000))
        video = None
        if content_type(post) == "video" and rng.random() < habit.play:
            video = self.watch(post)
            ms = max(ms, video["watched_ms"] + rng.randrange(200, 1500))
        if leave == "scroll" and rng.random() < LEAVE_TAB:
            self.exposed(post, impression, self.surface, position, ms, "hidden", video)
            self.wait(rng.randrange(20_000, 120_000))
            impression, ms, video = new_id(rng), self.dwell(post, 0.5, IDLE_MS), None
        self.tally("seen", post)
        says = self.wants_to_comment(post)
        opens = says or rng.random() < (explore.BUZZ_OPEN if buzz else habit.detail)
        # 새 카드는 말풍선과 ⋯로만 상세에 간다. 댓글을 쓰거나 몰린 글을 보러 가는 것은 그대로다
        stays = bool(self.card and opens and not says and not buzz)
        stays = stays and self.card.random() >= CARD_OPEN
        opens = opens and not stays
        unfolds = stays and len(post.get("excerpt") or "") > CUT
        if unfolds:
            ms = min(DETAIL_MS, ms + self.dwell(post, 1.5, DETAIL_MS))
        self.exposed(
            post, impression, self.surface, position, ms, "navigate" if opens else leave, video,
            unfolds=unfolds,
        )  # fmt: skip
        if opens:
            self.detail(post, says, impression)
        elif stays:
            self.after_reading(post, post, impression, came=True)
        like = habit.like * self.interest(post)
        if self.social:  # 평균은 그대로 두고 인기 있는 글에 몰리게 한다
            pull = random.Random(f"like-{post['id']}")
            like = like * rules.lognormal(pull, rules.MEASURED["like_spread"])
            like = min(0.9, like * self.warmth(post))
        if rng.random() < like:
            if self.touch("like", post, impression):
                self.tally("like", post)
                self.repost(post, impression)
        elif (
            not opens
            and ms >= 5000
            and self.surface == "home_recommended"
            and "not_interested" in self.can
            and not post.get("is_mine")
            and not post.get("liked_by_me")
            and not post.get("bookmarked_by_me")
            and ("like", post["id"]) not in self.touched
            and ("bookmark", post["id"]) not in self.touched
            and self.undo_rng.random() < READ_DISLIKE
        ):
            self.dislike(post, impression)

    def repost(self, post: dict, impression: str) -> None:
        """리포스트를 아는 서버의 남의 글만. 다른 행동의 난수 순서를 바꾸지 않게 따로 뽑는다."""
        if "reposted_by_me" not in post or post.get("is_mine"):
            return
        if random.Random(f"repost-{self.visit['account']}-{post['id']}").random() < REPOST:
            self.touch("repost", post, impression)

    def dislike(self, post: dict, impression: str) -> None:
        if "not_interested" not in self.can or post["id"] in self.undone:
            return
        path = f"/api/posts/{post['id']}/hide"
        status, _ = self.client.call("dislike", "PUT", path, {"impression_id": impression})
        if status == 204:
            self.log.touch(self.visit, "dislike", post["id"])
            self.undo("undislike", post["id"], path, UNDO_DISLIKE)

    def undo(self, action: str, post_id: int, path: str, chance: float) -> None:
        if self.undo_rng.random() >= chance:
            return
        self.wait(self.undo_rng.randint(2000, 8000))
        status, _ = self.client.call(action, "DELETE", path)
        if status == 204:
            self.undone.add(post_id)
            self.log.touch(self.visit, action, post_id)

    def exposed(
        self, post: dict, impression: str, surface: str, position, ms: int, reason: str, video=None,
        *, unfolds: bool = False,
    ) -> None:  # fmt: skip
        """ms만큼 머문 뒤 사라진 노출 하나. unfolds면 도중에 '더 보기'를 누른다(이벤트는 없다)."""
        started = self.clock.now().isoformat(timespec="milliseconds")
        if unfolds:
            self.wait(ms // 4)
            self.get("unfold", f"/api/posts/{post['id']}")
            self.wait(ms - ms // 4)
        else:
            self.wait(ms)
        self.seen[post["id"]] += 1
        self.emit(
            "post.exposed",
            {
                "impression_id": impression,
                "post_id": post["id"],
                "content_type": content_type(post),
                "surface": surface,
                "position": position,
            }
            # 서버가 번호를 줄 때만 넣는다. 옛 서버는 모르는 값이 든 노출을 버린다.
            | (
                {"feed_request_id": self.feed_request}
                if self.feed_request and surface == "home_recommended"
                else {}
            )
            | ({"started_at": started} if "started_at" in self.can else {})
            | self.shown(self.seen[post["id"]], ms, reason),
        )
        if video:
            about = {"impression_id": impression, "post_id": post["id"], "surface": surface}
            self.emit("video.watched", about | video)

    def shown(self, nth: int, ms: int, reason: str) -> dict:
        """글과 광고가 함께 쓰는, 한 번 보인 기록."""
        rng = self.rng
        return {
            "nth": nth,
            "visible_ms": ms,
            "max_continuous_ms": ms if rng.random() < 0.8 else int(ms * rng.uniform(0.5, 1)),
            "primary_ms": int(ms * rng.uniform(0.7, 1)),
            "max_ratio": round(rng.uniform(0.5, 1), 2),
            "exit_reason": reason,
        }

    # ---- 광고 (visit에 ads가 있을 때만) ----

    def place_ads(self, page: dict | None) -> dict[int, dict]:
        """화면의 views/feed/list.js와 같은 규칙. 5번 칸이면 네 번째 글 다음이다."""
        out = {}
        for ad in (page or {}).get("ads") or []:
            before = ad["slot_index"] - 2
            if 0 <= before < len(page["items"]) and ad["creative"]["id"] not in self.hidden_ads:
                out[page["items"][before]["id"]] = ad
        return out

    def look_ad(self, ad: dict, position: int) -> None:
        """광고 카드 하나. 1초를 채우면 유효 노출을 보내고, 성향에 따라 누르거나 숨긴다."""
        rng, creative, post = self.rng, ad["creative"], ad.get("post")
        trait = {key: float(self.ads[key]) for key in AD_KEYS}
        self.seen_ads[creative["id"]] += 1
        nth = self.seen_ads[creative["id"]]
        self.ads_today[creative["id"]] += 1
        again = self.ads_today[creative["id"]] - 1
        appeal = self.ad_effects.get("appeal", {}).get(str(creative["id"]), {})
        text = f"{creative['headline']} {creative['body']}"
        mine = any(word in text for word in (*self.words, *self.hot))
        token = {"impression_token": ad["impression_token"]}
        did, reason = [], "scroll"
        stay = trait["머무는_배수"] * (1.4 if mine else 1)
        sees = max(AD_WORN_OUT, math.exp(-wear(self.ad_effects, creative["id"]) * again))
        if rng.random() < 1 - (1 - min(0.9, AD_SKIP / stay)) * sees:
            ms = rng.randrange(80, 900)
            self.wait(ms)
        else:
            card = {
                "id": f"ad-{creative['id']}",
                "title": creative["headline"],
                "excerpt": creative["body"],
                "ad": True,  # 광고를 보는 시간은 look을 켜도 전과 같다
            }
            ms = max(AD_VIEW_MS, self.dwell(card, stay, IDLE_MS))
            self.wait(AD_VIEW_MS)
            self.emit("ad.viewed", token | {"visible_ms": AD_VIEW_MS})
            did.append("viewed")
            if self.life:
                self.ask_why(ad["impression_token"])
            self.wait(ms - AD_VIEW_MS)
            if post:
                for what, key in (("like", "좋아요"), ("bookmark", "저장")):
                    if rng.random() < trait[key] * (2 if mine else 1):
                        self.touch(what, post, ad=True)
                        did.append(what)
                if self.social and rng.random() < trait["댓글"] * (2 if mine else 1):
                    did += self.comment_ad(post, creative)
            # 같은 광고를 거듭 볼수록 덜 누르고 더 숨긴다.
            click = trait["관심_클릭" if mine else "무관심_클릭"] / nth * appeal.get("click", 1)
            if rng.random() < click:
                self.emit("ad.clicked", token)
                did.append("clicked")
                reason = "navigate"
            elif rng.random() < min(AD_HIDE_CAP, trait["숨기기"] * nth):
                status, _ = self.client.call("hide_ad", "PUT", f"/api/ads/{creative['id']}/hide")
                if status == 204:
                    self.hidden_ads.add(creative["id"])
                    did.append("hidden")
                    reason = "removed"
        if not reason == "navigate" and rng.random() < AD_SLIP:
            self.emit("ad.clicked", token)
            did.append("slipped")
            reason = "navigate"
        self.emit(
            "ad.exposed",
            token | {"surface": self.surface, "position": position} | self.shown(nth, ms, reason),
        )
        self.log.row(
            "ads.csv",
            self.visit["id"],
            creative["id"],
            nth,
            int(mine),
            ms,
            "+".join(did) or "skipped",
        )
        if reason == "navigate":
            self.land(creative, "slipped" in did, appeal, post)

    def land(self, creative: dict, brief: bool, appeal: dict, post: dict | None) -> None:
        """광고가 연결한 곳. 외부 주소는 열지 않고 다녀온 시간만 보낸다."""
        to = creative["landing"]
        if to["type"] == "post" and not brief:
            self.detail(
                {
                    "id": to["post_id"], "title": creative["headline"],
                    "excerpt": creative["body"], "ad": True,
                },
                ad=True,
            )  # fmt: skip
            self.won(to, appeal)
            return
        if to["type"] == "profile":
            self.get("profile", f"/api/users/{to['handle']}")
            self.get("my_posts", f"/api/users/{to['handle']}/posts")
        elif to["type"] == "post":
            self.get("post", f"/api/posts/{to['post_id']}")
        self.wait(self.rng.randrange(500, 2_500) if brief else self.rng.randrange(5_000, 45_000))
        if not brief:
            # 링크 광고의 좋아요는 광고에 딸린 글로 센다. 매력을 정한 소재만 돌아와서 누른다.
            self.won(to if not (appeal and post) else to | {"post_id": post["id"]}, appeal)

    def won(self, to: dict, appeal: dict) -> None:
        """광고를 보고 마음에 들었을 때. 성과 표는 누른 뒤에 한 팔로우와 좋아요만 전환으로 센다."""
        if to.get("post_id") and self.rng.random() < min(1, AD_LIKE * appeal.get("like", 1)):
            self.touch("like", {"id": to["post_id"]}, ad=True)
        if self.rng.random() < min(1, AD_FOLLOW * appeal.get("follow", 1)):
            self.follow_to(to["handle"], "ad")

    def post_case(self, case: dict) -> None:
        """신고받을 만한 글. 올린 번호를 적어 두어 그것만 신고하게 한다."""
        self.wait(self.rng.randrange(20_000, 90_000))
        title = case.get("title") or " ".join(case["content"].split())[:20]
        wrote = self.say("write", "/api/posts", {"title": title, "content": case["content"]})
        if wrote and cases.POSTED:
            cases.POSTED.add(case["id"], wrote["id"])

    def report(self, wanted: dict) -> None:
        post_id = cases.POSTED and cases.POSTED.ids.get(wanted["case"])
        if not post_id or self.get("post", f"/api/posts/{post_id}") is None:
            return
        self.wait(self.rng.randrange(4_000, 20_000))
        body = {"target_type": "post", "target_id": post_id, "reason_code": wanted["reason"]}
        status, _ = self.client.call("report", "POST", "/api/reports", body)
        self.log.row(
            "reports.csv", self.visit["id"], wanted["case"], post_id, wanted["reason"], status
        )

    def comment_ad(self, post: dict, creative: dict) -> list[str]:
        body = words.BOOK.ad_comment(self.rng, self.social["casual"], creative["body"], self.hour)
        if body is None or self.comments >= self.most_comments:
            return []
        self.wait(self.rng.randrange(4_000, 20_000))
        self.comments += 1
        said = self.say("comment", f"/api/posts/{post['id']}/comments", {"content": body})
        return ["comment"] if said else []

    def promote(self) -> None:
        """광고주 역할. 관리자가 광고주로 등록한 회원만, 살아 있는 홍보가 없을 때 하나를 낸다.

        심사와 집행 시작은 사람이 한다. 등록되지 않았으면 아무것도 쓰지 않는다.
        """
        me = self.get("profile", "/api/auth/me")
        if not me or not me.get("is_advertiser"):
            return
        mine = self.get("promotions", "/api/ads/campaigns")
        if mine is None or any(row["state"] not in ("ended", "rejected") for row in mine["items"]):
            return
        copy = words.BOOK.ad(self.rng, self.visit["trade"])
        if copy is None:
            return
        self.wait(self.rng.randrange(20_000, 90_000))
        wrote = self.say("write", "/api/posts", {k: copy[k] for k in ("title", "content", "tags")})
        if wrote is None:
            return
        self.wait(self.rng.randrange(10_000, 40_000))
        body = {
            "post_id": wrote["id"],
            "headline": copy["headline"],
            "body": copy["body"],
            "audience": "interest" if copy["tags"] else "all",
            "days": 7,
        }
        status, answer = self.client.call("promote", "POST", "/api/ads/campaigns", body)
        if status == 201:
            self.log.row("said.csv", self.visit["id"], "promote", wrote["id"], answer["id"])

    def watch(self, post: dict) -> dict:
        """API가 동영상 길이를 주지 않아 글마다 8~60초로 정해 쓴다."""
        rng = self.rng
        duration = random.Random(f"video-{post['id']}").randrange(8_000, 60_000)
        done = rng.random() < self.habit.finish
        covered = max(
            300, int(duration * (rng.uniform(0.95, 1) if done else rng.betavariate(1.5, 3)))
        )
        replays = int(done and rng.random() < 0.1)
        seeks = 0 if done else rng.choices((0, 1, 2), (85, 12, 3))[0]
        # 건너뛰면 본 구간보다 멀리 간다.
        reach = min(duration, covered + int(seeks and (duration - covered) * rng.random()))
        pauses = rng.choices((0, 1, 2), (7, 2, 1))[0]
        return {
            "duration_ms": duration,
            "watched_ms": covered * (1 + replays),
            "covered_ms": covered,
            "max_progress_pct": reach * 100 // duration,
            "play_count": 1 + pauses + replays,
            "pause_count": pauses,
            "seek_count": seeks,
            "replay_count": replays,
            "autoplay": False,
            "completed": covered >= duration * 0.95,
        }

    def detail(
        self, post: dict, says: bool = False, came: str | None = None, *, ad: bool = False
    ) -> dict | None:
        """연 글을 준다. 지워진 글이면 None."""
        full = self.get("post", f"/api/posts/{post['id']}")
        if full is None:
            return None
        comments = self.get("comments", f"/api/posts/{post['id']}/comments")
        impression = new_id(self.rng)
        self.emit(
            "post.viewed",
            {"impression_id": impression, "post_id": post["id"]}
            | ({"from_impression_id": came} if came and self.links else {}),
        )
        ms = self.dwell(post, 1.5, DETAIL_MS)
        self.exposed(full, impression, "post_detail", None, ms, "navigate")
        comment = (lambda: self.write_comment(full, comments, impression)) if says else None
        self.after_reading(post, full, impression, came=bool(came), comment=comment, ad=ad)
        return full

    def after_reading(
        self, post: dict, full: dict, impression: str, *, came: bool, comment=None, ad=False
    ) -> None:
        """글을 다 읽은 뒤 저장하고, 댓글을 쓰고, 작성자나 태그로 옮겨 간다."""
        save = BOOKMARK.get(self.visit["type"], BOOKMARK_OTHER)
        if self.social:
            save = max(save, rules.ASSUMED["save"])
        if came:  # 피드에서 연 글만. 검색 결과는 거의 관심사 글이라 평균이 올라간다
            save *= self.interest(post)
        if self.rng.random() < save:
            if self.touch("bookmark", full, impression, ad=ad) and came:
                self.tally("bookmark", post)
        if comment and not full.get("is_mine"):
            comment()
            self.tally("comment", post)
        if self.social:
            self.follow(full)
        if self.life and not ad:
            self.after_detail(full)

    # ---- 글과 댓글 (visit에 social이 있을 때만) ----

    @property
    def hour(self) -> int:
        return self.clock.now().astimezone(plan_day.KST).hour

    def wants_to_comment(self, post: dict) -> bool:
        """댓글이 몰리는 글은 모두에게 같고, 오래된 글에는 잘 달리지 않는다."""
        if not self.social or self.comments >= self.most_comments:
            return False
        if self.is_quiet(post):
            return False
        pull = rules.lognormal(random.Random(f"talk-{post['id']}"), rules.MEASURED["post_spread"])
        hours = (self.clock.now() - when(post["created_at"])).total_seconds() / 3600
        age = max(rules.freshness(max(0, hours)), rules.ASSUMED["old_post"])
        chance = self.social["comments"] / max(1, self.visit["views"]) * 3
        return self.rng.random() < min(
            0.6, chance * pull * age * self.warmth(post) * self.interest(post)
        )

    def is_quiet(self, post: dict) -> bool:
        return bool(self.quiet) and (post.get("author") or {}).get("handle") in self.quiet

    def warmth(self, post: dict) -> float:
        """전에 주고받은 사이일수록 더 반응한다."""
        handle = (post.get("author") or {}).get("handle")
        close = FRIEND if self.life and handle in self.life["friends"] else 1.0
        return max(close, memory.MEMORY.warmth(self.who, handle)) if self.who else close

    def say(self, name: str, path: str, body: dict) -> dict | None:
        status, answer = self.client.call(name, "POST", path, body)
        if status == 201:
            self.log.row(
                "said.csv",
                self.visit["id"],
                name,
                path.split("/")[3] if "posts/" in path else "",
                answer["id"],
            )
            return answer
        return None

    def write_post(self) -> None:
        story = None
        # 뜨는 주제로 쓰기로 했으면 그것을 쓴다.
        if self.who and not self.social.get("trend") and self.rng.random() < memory.TELL:
            story = memory.MEMORY.next_story(self.who, self.rng, self.clock.now(), self.hour)
        body = story and {key: story[key] for key in ("title", "content", "tags")}
        # 가상 회사는 준비한 글을 쓴다.
        body = self.visit.get("say") or body or self.usual_post()
        if body is None:
            return
        if not self.visit.get("say"):
            body = with_content_tags(body)
        self.wait(self.rng.randrange(20_000, 90_000))
        wrote = self.say("write", "/api/posts", body)
        if wrote and self.who:
            memory.MEMORY.wrote(self.who, wrote["id"], body, self.clock.now(), story)

    def usual_post(self) -> dict | None:
        tags = [
            word for word in self.rng.sample(self.words, min(2, len(self.words))) if " " not in word
        ]
        return words.BOOK.post(
            self.rng, self.social["topic"], self.social["casual"], tags, self.hour
        )

    def write_comment(self, post: dict, page: dict | None, impression: str) -> None:
        rng = self.rng
        others = [
            c for c in (page or {}).get("items", []) if c["status"] == "active" and not c["is_mine"]
        ]
        reply = bool(others) and rng.random() < rules.ASSUMED["reply_share"]
        casual = self.social["casual"]
        said = post.get("content") or ""
        if reply:
            fits = words.BOOK.answer(rng, casual, said, others, self.hour)
            to, text = fits or (rng.choice(others), words.BOOK.reply(rng, casual, self.hour))
            body = {"content": text, "impression_id": impression, "reply_to_id": to["id"]}
        else:
            body = {
                "content": words.BOOK.comment(rng, casual, said, self.hour),
                "impression_id": impression,
            }
        self.wait(rng.randrange(4_000, 20_000))
        self.comments += 1
        said = self.say("reply" if reply else "comment", f"/api/posts/{post['id']}/comments", body)
        if said and self.life:
            self.look_back(said, body["content"])
        if said and self.who and not reply:
            memory.MEMORY.met(self.who, (post.get("author") or {}).get("handle"))

    def answer_comments(self) -> None:
        """내 최근 글에 달린 댓글에 답한다. 답글이 이미 있는 댓글은 지나친다."""
        me = self.get("profile", "/api/auth/me")
        if me and self.who:
            memory.MEMORY.know(me["handle"])
        mine = me and self.get("my_posts", f"/api/users/{me['handle']}/posts", limit=5)
        for post in (mine or {}).get("items", []):
            if not post["comment_count"]:
                continue
            page = self.get("comments", f"/api/posts/{post['id']}/comments")
            for comment in (page or {}).get("items", [])[:5]:
                if comment["is_mine"] or comment["status"] != "active" or comment["reply_count"]:
                    continue
                ready, later = None, False
                if self.who:
                    ready, later = memory.MEMORY.answer(
                        self.who, post, comment, self.rng, self.clock.now()
                    )
                if ready or not later and self.rng.random() < self.social["answer"]:
                    self.wait(self.rng.randrange(3_000, 12_000))
                    thanks = words.BOOK.thanks(self.rng, self.social["casual"], self.hour)
                    body = {
                        "content": ready or thanks,
                        "reply_to_id": comment["id"],
                    }
                    self.say("reply", f"/api/posts/{post['id']}/comments", body)

    def follow(self, post: dict) -> None:
        author = post.get("author")
        if not author or post.get("is_mine") or self.follows >= rules.ASSUMED["follows_a_visit"]:
            return
        if self.rng.random() < rules.ASSUMED["follow"]:
            self.follow_to(author["handle"], post["id"])

    def follow_to(self, handle: str, seen: int | str) -> bool:
        """seen은 어디에서 보고 팔로우했는지. 글 번호이거나 ad다."""
        self.follows += 1
        status, _ = self.client.call("follow", "PUT", f"/api/users/{handle}/follow")
        if status == 204:
            self.log.row("said.csv", self.visit["id"], "follow", seen, handle)
            if self.who:
                memory.MEMORY.met(self.who, handle)
        return status == 204

    def unfollow(self, handle: str) -> None:
        self.wait(self.rng.randrange(2_000, 8_000))
        status, _ = self.client.call("unfollow", "DELETE", f"/api/users/{handle}/follow")
        if status == 204:
            self.log.row("said.csv", self.visit["id"], "unfollow", "", handle)

    def results(self, query: str, scope: str, before: dict | None = None, **params) -> dict | None:
        """검색 결과 한 쪽. before가 있으면 그 결과에서 탭이나 정렬을 바꾼 것이다."""
        path = "/api/search?" + urlencode({"q": query, "scope": scope} | params)
        if "search_click" not in self.can:
            status, body = self.client.call("search", "GET", path)
            return body if status == 200 else None
        headers = {"X-Search-Visit": self.session}
        if before:
            headers["X-Search-Context"] = (before.get("tracking") or {}).get("context") or "-"
        status, body = self.client.call("search", "GET", path, None, headers)
        return body if status == 200 else None

    def search(self, query: str, again: bool = True) -> bool:
        """찾은 글을 열었으면 True."""
        rng = self.rng
        if self.picked:  # 화면이 준 말을 눌렀다
            self.picked = False
        elif self.life:
            query = self.type_words(query)
        else:
            self.wait(rng.randrange(2_000, 6_000))  # 검색어를 적는 시간
        scope = rng.choices(list(SCOPES), list(SCOPES.values()))[0]
        body = self.results(query, scope)
        if body is None:
            return False
        params = {}
        if "search_click" in self.can and rng.random() < REFINE:
            self.wait(rng.randrange(1_000, 5_000))
            changed, params = ("posts", {}) if scope != "posts" else (scope, {"sort": "popular"})
            if newer := self.results(query, changed, body, **params):
                body, scope = newer, changed
            else:
                params = {}
        found = body["sections"]["posts"] if scope == "all" else body["items"]
        found = found if scope != "tags" else []
        self.wait(rng.randrange(1_000, 5_000))  # 결과를 훑는 시간
        if scope == "posts" and body.get("next_cursor") and rng.random() < NEXT_PAGE:
            # 같은 검색의 다음 쪽. 순위는 서버가 앞 쪽에 이어서 매긴다.
            more = self.results(query, scope, body, **params, cursor=body["next_cursor"])
            if more and more["items"]:
                body, found = more, more["items"]
                self.log.row("search_pages.csv", self.visit["id"], len(found))
                self.wait(rng.randrange(1_000, 5_000))
        opened = 0
        if found and rng.random() < OPEN_RESULT:
            place = min(len(found) - 1, int(rng.expovariate(0.6)))  # 위쪽 결과를 더 누른다
            tokens = (body.get("tracking") or {}).get("posts") or []
            if "search_click" in self.can and place < len(tokens):
                self.emit("search.result_clicked", {"result_token": tokens[place]})
            self.detail(found[place])
            opened = place + 1
        self.log.search(self.visit, scope, len(found), opened)
        if not again or scope == "tags" or opened:
            return bool(opened)
        if self.life and not found and (word := self.suggested(query, scope, body)):
            self.picked = True
            return self.search(word, again=False)
        # 한 번만 바꿔 찾는다. 바꿀 말을 지어 둔 검색어는 그것을, 없으면 흔한 말을 쓴다.
        better = words.BOOK.rewrite(rng, query)
        if rng.random() < (REWRITE if found else RETRY_SEARCH) and (better or not found):
            return self.search(better or rng.choice(plan_day.COMMON_TERMS), again=False)
        return False

    def touch(
        self, what: str, post: dict, impression: str | None = None, *, ad: bool = False
    ) -> bool:
        """이미 누른 반응과 취소한 글은 건드리지 않는다. 광고 성과는 취소하지 않는다."""
        mark = {
            "like": "liked_by_me", "bookmark": "bookmarked_by_me", "repost": "reposted_by_me",
        }[what]  # fmt: skip
        if post.get(mark) or post["id"] in self.undone or (what, post["id"]) in self.touched:
            return False
        if what == "like" and self.is_quiet(post):
            return False
        self.touched.add((what, post["id"]))
        body = {"impression_id": impression} if impression else None
        path = f"/api/posts/{post['id']}/{what}"
        status, _ = self.client.call(what, "PUT", path, body)
        if status == 204:
            self.log.touch(self.visit, what, post["id"])
            if not ad:
                self.undo("un" + what, post["id"], path, UNDO_TOUCH)
        return status == 204


class VirtualClock:
    """기다리지 않고 시각만 옮긴다. 전송 없는 시험에서 쓴다."""

    def __init__(self, start: float) -> None:
        self._now = datetime.fromtimestamp(start, UTC)

    def now(self) -> datetime:
        return self._now

    def sleep(self, seconds: float) -> None:
        self._now += timedelta(seconds=max(0.0, seconds))
