"""일주일 동안 늘려 돌리려고 더한 행동(simulation/live).

로그인 나눠 보내기, 광고 뒤 행동, 검색어 바꾸기, 떠나는 회원, 신고를 본다.
"""

import importlib
import json
import random
import threading
import time
from collections import Counter, defaultdict
from datetime import date, timedelta

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from tests.ads.test_serving import ads_on, brand, make_ad  # noqa: F401
from tests.events.test_live_simulator import (  # noqa: F401
    CONFIG,
    go,
    live,
    persona,
    scenario,
    sent,
    visit,
    world,
)
from tmi_sns.modules.accounts.models import User
from tmi_sns.modules.moderation.models import Report
from tmi_sns.modules.posts.models import Bookmark, HiddenPost, Post, PostLike
from tmi_sns.modules.social.models import Follow

# test_live_simulator가 simulation/live를 경로에 넣는다.
cases = importlib.import_module("cases")
words = importlib.import_module("words")

FIRST = date(2026, 12, 30)
SOCIAL = {"comments": 0, "post": False, "answer": 0, "topic": "라떼", "casual": True}
CLICKS = dict.fromkeys(scenario.AD_KEYS, "0") | {
    "머무는_배수": "50",
    "관심_클릭": "1",
    "무관심_클릭": "1",
}


# ---- 켤 때 로그인이 몰리지 않게 ----


def test_logins_wait_in_line_but_the_rest_do_not(tmp_path):
    guard = live.Guard(CONFIG | {"logins_per_second": 20}, live.Stopper(tmp_path))
    done = defaultdict(list)

    def ask(name):
        guard.turn(name)
        done[name].append(time.monotonic())

    began = time.monotonic()
    names = ["login", "signup"] * 5 + ["feed"] * 10
    threads = [threading.Thread(target=ask, args=(name,)) for name in names]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    doors = sorted(done["login"] + done["signup"])
    assert len(doors) == 10 and doors[-1] - doors[0] >= 0.4
    assert max(done["feed"]) - began < 0.3


def test_late_visits_do_not_start_all_at_once(world, monkeypatch):  # noqa: F811
    config, root = world
    late = [visit(n, n, start=time.time() - 60, queries=[], views=5) for n in range(5)]
    world = config | {"starts_per_second": 1}, root
    _, folder, _ = go(monkeypatch, world, late)
    begins = sorted(float(row[2]) for row in live.rows(folder, "visits.csv"))
    assert len(begins) == 5 and begins[-1] - begins[0] >= 3


# ---- 광고를 누른 뒤 ----


def test_follow_after_a_click_counts_for_the_advertiser(world, engine, make_ad, sent, monkeypatch):  # noqa: F811
    make_ad(bid_type="cpc", bid_amount=100, cap=99)
    monkeypatch.setattr(scenario, "AD_SLIP", 0)
    monkeypatch.setattr(scenario, "AD_FOLLOW", 1)
    monkeypatch.setitem(scenario.rules.ASSUMED, "follow", 0)
    _, folder, _ = go(monkeypatch, world, [visit(n, n, ads=CLICKS, queries=[]) for n in range(4)])
    assert not live.rows(folder, "errors.csv")
    clicked = {row[0] for row in live.rows(folder, "ads.csv") if "clicked" in row[5]}
    followed = [row for row in live.rows(folder, "said.csv") if row[1] == "follow"]
    assert clicked and {row[0] for row in followed} == clicked
    assert {(row[2], row[3]) for row in followed} == {("ad", "brand1")}
    with Session(engine) as db:
        brand_id = db.scalar(select(User.id).where(User.handle == "brand1"))
        count = select(func.count()).select_from(Follow).where(Follow.followee_id == brand_id)
        assert db.scalar(count) == len(clicked)


def test_like_after_a_click_goes_to_the_linked_post(world, engine, make_ad, monkeypatch):  # noqa: F811
    with Session(engine) as db:
        owner = db.scalar(select(User.id).where(User.handle == "brand1"))
        linked = db.scalar(select(Post.id).where(Post.author_id == owner).limit(1))
    make_ad(bid_type="cpc", bid_amount=100, cap=99, landing_type="post", landing_post_id=linked)
    monkeypatch.setattr(scenario, "AD_SLIP", 0)
    # 광고를 누르기 전 일반 피드에서 같은 글에 반응·취소하지 않게 한다.
    # 취소한 글은 다시 반응하지 않는 기존 정책은 유지하고 광고 랜딩만 시험한다.
    for kind, habit in scenario.HABITS.items():
        monkeypatch.setitem(scenario.HABITS, kind, habit._replace(like=0, detail=0))
        monkeypatch.setitem(scenario.BOOKMARK, kind, 1)
    monkeypatch.setattr(scenario, "DISLIKE", 0)
    monkeypatch.setattr(scenario, "READ_DISLIKE", 0)
    monkeypatch.setattr(scenario, "UNDO_TOUCH", 1)
    monkeypatch.setattr(scenario, "AD_LIKE", 1)
    visits = [visit(n, n, ads=CLICKS, queries=[]) for n in range(4)]
    _, folder, _ = go(monkeypatch, world, visits)
    assert not live.rows(folder, "errors.csv")
    clicked = {row[0] for row in live.rows(folder, "ads.csv") if "clicked" in row[5]}
    handles = {v["member"]["handle"] for v in visits if v["id"] in clicked}
    with Session(engine) as db:
        expected = set(db.scalars(select(User.id).where(User.handle.in_(handles))))
        assert len(expected) == len(clicked) > 0
        likes = set(db.scalars(select(PostLike.user_id).where(PostLike.post_id == linked)))
        saves = set(db.scalars(select(Bookmark.user_id).where(Bookmark.post_id == linked)))
        assert likes == expected
        assert saves == expected


def test_a_slip_is_not_a_conversion(world, make_ad, monkeypatch):  # noqa: F811
    make_ad(cap=99)
    monkeypatch.setattr(scenario, "AD_SLIP", 1)
    monkeypatch.setattr(scenario, "AD_FOLLOW", 1)
    monkeypatch.setitem(scenario.rules.ASSUMED, "follow", 0)
    ads = CLICKS | {"관심_클릭": "0", "무관심_클릭": "0"}
    _, folder, _ = go(monkeypatch, world, [visit(1, ads=ads, queries=[])])
    assert "slipped" in str(live.rows(folder, "ads.csv"))
    assert not [row for row in live.rows(folder, "said.csv") if row[1] == "follow"]


# ---- 관심 없음 ----


def test_skipped_recommendations_can_be_disliked(world, engine, sent, monkeypatch):  # noqa: F811
    monkeypatch.setattr(scenario, "UNDO_DISLIKE", 0)
    monkeypatch.setattr(scenario, "DISLIKE", 1)
    monkeypatch.setattr(scenario.Visitor, "appeal", lambda *_: (1.0, False))
    habit = scenario.HABITS["TALKER"]._replace(skip=1)
    monkeypatch.setitem(scenario.HABITS, "TALKER", habit)
    visits = [
        visit(n, n, type="TALKER", tab=tab, queries=[], views=5)
        for n, tab in enumerate(("recommended", "latest"))
    ]
    _, folder, _ = go(monkeypatch, world, visits)
    assert not live.rows(folder, "errors.csv")
    with Session(engine) as db:
        hidden = db.execute(select(HiddenPost.user_id, HiddenPost.post_id)).all()
    # 추천 탭에서만 누를 수 있다.
    assert len(hidden) == 5 and len({user for user, _ in hidden}) == 1
    assert [row[1] for row in live.rows(folder, "touches.csv")] == ["dislike"] * 5


# ---- 검색어 바꾸기 ----


def test_people_search_again_with_a_better_word(world, monkeypatch):  # noqa: F811
    book = words.Book()
    book.rewrites["라떼"] = ["오트 라떼"]
    monkeypatch.setattr(words, "Book", lambda *_: book)
    monkeypatch.setattr(scenario, "OPEN_RESULT", 0)
    monkeypatch.setattr(scenario, "REWRITE", 1)
    monkeypatch.setattr(scenario, "SCOPES", {"posts": 1})
    asked, real = [], scenario.Visitor.results

    def results(self, query, scope, *rest, **more):
        asked.append(query)
        return real(self, query, scope, *rest, **more)

    monkeypatch.setattr(scenario.Visitor, "results", results)
    monkeypatch.setattr(scenario, "REFINE", 0)
    go(monkeypatch, world, [visit(1, queries=["라떼"])])
    assert asked == ["라떼", "오트 라떼"]  # 한 번만 바꾼다


def test_shipped_rewrites_cover_what_people_search_for():
    book = words.Book(live.PHRASES)
    terms = {t for own in scenario.plan_day.SEARCH_TERMS.values() for t in own}
    assert terms <= book.rewrites.keys()
    assert all(new != old for old, pool in book.rewrites.items() for new in pool)
    assert words.Book().rewrite(random.Random(1), "라떼") is None


# ---- 떠나는 회원 ----


def test_leavers_fade_and_never_return(monkeypatch):
    people = [persona(n, **{"활동_요일_cron": "0-6"}) for n in range(400)]
    monkeypatch.setattr(live.plan_day, "load", lambda _: people)
    days = {str(FIRST + timedelta(n)): 200 if n < 2 else 350 for n in range(9)}
    config = CONFIG | {"days": days, "leave": 0.2, "night": {"0": 100}}
    came = defaultdict(list)
    for text in days:
        day = date.fromisoformat(text)
        for account, count in Counter(v["account"] for v in live.day_plan(config, day)).items():
            came[account].append((day, count))
    last_day = date.fromisoformat(max(days))
    left = {a: seen for a, seen in came.items() if seen[-1][0] < last_day}
    assert set(came) == set(range(350)) and 0.12 < len(left) / 350 < 0.28
    for account, seen in left.items():
        joined = FIRST if account < 200 else FIRST + timedelta(2)
        assert 1 <= (seen[-1][0] - joined).days <= 4
        assert seen[-1][1] == 1  # 마지막 날에는 한 번만 들른다
        assert [d for d, _ in seen] == [joined + timedelta(n) for n in range(len(seen))]
    stay = config | {"leave": 0}
    assert len(live.day_plan(stay, last_day)) > len(live.day_plan(config, last_day))


# ---- 신고 ----


@pytest.fixture
def written(tmp_path):
    folder = tmp_path / "words"
    folder.mkdir()
    kinds = ("spam", "abuse", "privacy", "etc", "normal")
    rows = [
        {"id": f"case-{n}", "intended": kinds[n % 5], "content": f"시험 글 {n}"} for n in range(60)
    ]
    (folder / "cases.jsonl").write_text("\n".join(json.dumps(r) for r in rows), encoding="utf-8")
    return folder


def day_of_visits() -> list[dict]:
    start = 1_798_600_000
    people = [visit(n, n % 40, social=SOCIAL, start=start + n * 600) for n in range(120)]
    firm = visit(900, live.COMPANY_ACCOUNT, social=SOCIAL, start=start)
    return [firm, *people, visit(901, 41, join=True, social=SOCIAL, start=start)]


def test_each_case_is_written_once_and_reported_later_by_others(written):
    used = []
    for turn in range(-1, 4):
        visits = day_of_visits()
        cases.add(visits, FIRST + timedelta(turn), {"from": str(FIRST), "a_day": 25}, 1, written)
        writers = {v["case"]["id"]: v for v in visits if "case" in v}
        assert len(writers) == {-1: 0, 0: 25, 1: 25, 2: 10, 3: 0}[turn]
        used += writers
        for v in visits:
            if v["join"] or v["account"] >= cases.COMPANY:
                assert not {"case", "reports"} & set(v)
            for one in v.get("reports", ()):
                writer = writers[one["case"]]
                assert v["account"] != writer["account"] and one["reason"] in cases.REASONS
                assert v["start"] >= writer["start"] + cases.LATER
    assert len(used) == len(set(used)) == 60


def test_only_our_own_cases_are_reported(world, engine, sent, monkeypatch):  # noqa: F811
    config, root = world
    case = {"id": "case-1", "intended": "spam", "content": "좋아요 눌러 주면 나도 눌러 줄게"}
    ask = [{"case": "case-1", "reason": "spam"}, {"case": "case-9", "reason": "abuse"}]
    world = (config | {"reports": {"from": "2026-12-30", "a_day": 1}}, root)
    go(monkeypatch, world, [visit(1, 0, case=case, queries=[])])
    _, folder, _ = go(monkeypatch, world, [visit(n, n, reports=ask, queries=[]) for n in (2, 3)])
    assert not live.rows(folder, "errors.csv")
    with Session(engine) as db:
        post = db.scalar(select(Post).where(Post.content == case["content"]))
        found = db.execute(select(Report.target_type, Report.target_id, Report.reason_code)).all()
    # 올리지 않은 case-9는 신고하지 않는다.
    assert [tuple(row) for row in found] == [("post", post.id, "spam")] * 2
    assert [row[4] for row in live.rows(folder, "reports.csv")] == ["201", "201"]


def test_new_behaviour_is_off_unless_asked(monkeypatch):
    monkeypatch.setattr(live.plan_day, "load", lambda _: [persona(n) for n in range(200)])
    visits = live.day_plan(CONFIG | {"days": {str(FIRST): 100}}, FIRST)
    assert visits and not [v for v in visits if "case" in v or "reports" in v]
