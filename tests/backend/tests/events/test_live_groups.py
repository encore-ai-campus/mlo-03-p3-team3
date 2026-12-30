"""요청서 5의 회원 묶음, 요청서 6의 팔로우 취소, 요청서 2의 검색 다음 쪽(simulation/live)."""

import importlib
from collections import Counter
from datetime import date, timedelta

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from tests.events.test_live_simulator import (  # noqa: F401
    CONFIG,
    go,
    live,
    scenario,
    sent,
    visit,
    world,
)
from tmi_sns.core.config import settings
from tmi_sns.modules.accounts.models import User
from tmi_sns.modules.posts.models import Post, PostLike
from tmi_sns.modules.social.models import Follow

groups = importlib.import_module("groups")
START = date(2027, 1, 1)
SIZES = {
    "regular": 20,
    "heavy": 15,
    "fading": 20,
    "stopped": 20,
    "returning": 15,
    "unanswered": 10,
}
GROUPS = {"from": "2027-01-01", "first": 600, "sizes": SIZES}
PLAN = CONFIG | {
    "days": {str(START + timedelta(n)): 900 for n in range(-1, 5)},
    "holidays": ["2027-01-01"],
    "stay": 0.8,
    "social": 1,
    "night": {"0": 40, "3": 10, "22": 40},
}
SOCIAL = {"comments": 0, "post": False, "answer": 0, "topic": "라떼", "casual": True}


def day_of(turn: int, **changes) -> list[dict]:
    return live.day_plan(PLAN | {"groups": GROUPS} | changes, START + timedelta(turn))


# ---- 회원 묶음 ----


@pytest.mark.parametrize("turn", range(5))
def test_groups_come_only_on_their_days(turn):
    visits = day_of(turn)
    came = Counter(name for _, name in {(v["account"], v["group"]) for v in visits if "group" in v})
    away = {2: {"returning"}, 3: {"returning", "stopped"}, 4: {"stopped"}, 5: {"stopped"}}
    want = {k: n for k, n in SIZES.items() if k not in away.get(turn + 1, set())}
    assert came == want
    # 묶음 회원의 방문은 밤에 더한 것까지 모두 표를 따른다.
    assert all(("group" in v) == (600 <= v["account"] < 700) for v in visits)
    assert len({v["id"] for v in visits}) == len(visits)
    assert visits == sorted(visits, key=lambda v: (v["start"], v["id"]))


@pytest.mark.parametrize("turn", range(-1, 5))
def test_everyone_else_keeps_the_same_plan(turn):
    before = [v for v in day_of(turn, groups=None) if not 600 <= v["account"] < 700]
    after = [v for v in day_of(turn) if not 600 <= v["account"] < 700]
    assert before == [{k: x for k, x in v.items() if k != "quiet"} for v in after]
    assert before


def test_activity_falls_and_writers_write():
    views, visits = [], []
    for turn in range(4):
        mine = [v for v in day_of(turn) if v.get("group") == "fading"]
        views.append(sum(v["views"] for v in mine))
        visits.append(len(mine))
        last = [v for v in day_of(turn) if v.get("group") == "unanswered"]
        assert len({v["account"] for v in last if v["social"]["post"]}) == 10
    assert views[0] > views[1] > views[2] > views[3] == 20 * scenario.MIN_VIEWS
    assert visits[0] == 100 and visits[2] == visits[3] == 20


def test_people_who_join_that_day_join_once():
    days = {"2027-01-01": 900}
    visits = live.day_plan(PLAN | {"groups": GROUPS, "days": days}, START)
    joins = Counter(v["account"] for v in visits if v["join"])
    assert set(joins.values()) == {1} and set(range(600, 700)) <= joins.keys()


def test_wrong_groups_are_refused():
    with pytest.raises(SystemExit):
        day_of(0, groups=GROUPS | {"sizes": {"모름": 3}})
    with pytest.raises(SystemExit):
        day_of(0, groups=GROUPS | {"first": 850})
    with pytest.raises(SystemExit):
        day_of(0, social=0)


def test_no_likes_or_comments_for_the_unanswered(world, engine, monkeypatch):  # noqa: F811
    monkeypatch.setitem(
        scenario.HABITS, "TALKER", scenario.HABITS["TALKER"]._replace(like=1, skip=0, detail=1)
    )
    social = SOCIAL | {"comments": 8}
    visits = [
        visit(n, n, type="TALKER", queries=[], social=dict(social), quiet=["writer"])
        for n in range(3)
    ]
    _, folder, _ = go(monkeypatch, world, visits)
    assert not live.rows(folder, "errors.csv")
    said = [row for row in live.rows(folder, "said.csv") if row[1] in ("comment", "reply")]
    with Session(engine) as db:
        writer = db.scalar(select(User.id).where(User.handle == "writer"))
        likes = select(func.count()).select_from(PostLike).join(Post, Post.id == PostLike.post_id)
        assert db.scalar(likes.where(Post.author_id == writer)) == 0
    assert said == []


def test_groups_stay_out_of_chats_and_are_counted(tmp_path):
    config = PLAN | {
        "groups": GROUPS
        | {"first": 5, "sizes": {"stopped": 3, "regular": 3}, "from": "2026-12-30"},
        "days": {"2026-12-31": 12, "2027-01-01": 12},
        "night": {},
    }
    folder = live.dry_run(config, START, tmp_path)
    text = live.report(folder)
    (stopped,) = [line.split() for line in text.splitlines() if line.startswith("활동 중단")]
    (regular,) = [line.split() for line in text.splitlines() if line.startswith("일반")]
    assert stopped[2:6] == ["3", "0", "0", "0"] and regular[1:5] == ["3", "3", "3", "0"]


# ---- 팔로우 취소 ----


def test_only_earlier_follows_are_undone_and_the_first_people_never(tmp_path):
    for day, lines in {
        "2026-12-29": ["1229-P1-1,follow,3,a", "1229-P7-1,follow,3,b", "1229-P7-1,follow,3,c"],
        "2026-12-30": ["1230-P7-1,unfollow,,c", "1230-P7-1,write,,9"],
        "2026-12-31": ["1231-P7-1,follow,3,d"],
    }.items():
        (tmp_path / "state" / day).mkdir(parents=True)
        (tmp_path / "state" / day / "said.csv").write_text(
            "\n".join(lines) + "\n", encoding="utf-8"
        )
    day = date(2026, 12, 31)
    pairs = live.followed(tmp_path, day)
    assert pairs == [("P1", "a"), ("P7", "b")]
    visits = [visit(1, 1, id="1231-P1-1"), visit(2, 7, id="1231-P7-1")]
    live.add_unfollows(visits, pairs, {"rate": 1, "keep": 5}, day, 1)
    assert "unfollow" not in visits[0] and visits[1]["unfollow"] == ["b"]
    many = [("P7", str(n)) for n in range(2000)]
    live.add_unfollows(few := [visit(3, 7, id="1231-P7-1")], many, {"rate": 0.02}, day, 1)
    assert 20 < len(few[0]["unfollow"]) < 65


def test_unfollow_reaches_the_service(world, engine, monkeypatch):  # noqa: F811
    monkeypatch.setitem(scenario.rules.ASSUMED, "follow", 0)
    follow = visit(1, queries=[], views=5)
    go(monkeypatch, world, [follow])
    with Session(engine) as db:
        me = db.scalar(select(User.id).where(User.handle == follow["member"]["handle"]))
        writer = db.scalar(select(User.id).where(User.handle == "writer"))
        db.add(Follow(follower_id=me, followee_id=writer))
        db.commit()
    _, folder, _ = go(monkeypatch, world, [visit(2, queries=[], views=5, unfollow=["writer"])])
    assert [row[1:] for row in live.rows(folder, "said.csv")] == [["unfollow", "", "writer"]]
    with Session(engine) as db:
        assert db.scalar(select(func.count()).select_from(Follow)) == 0


# ---- 검색 다음 쪽 ----


@pytest.mark.parametrize("share", [0, 1])
def test_the_second_page_belongs_to_the_same_search(world, sent, monkeypatch, share):  # noqa: F811
    monkeypatch.setattr(settings, "impression_signing_key", "k" * 32)
    monkeypatch.setattr(scenario, "NEXT_PAGE", share)
    monkeypatch.setattr(scenario, "SCOPES", {"posts": 1})
    monkeypatch.setattr(scenario, "OPEN_RESULT", 1)
    asked = []
    results = scenario.Visitor.results

    def spy(self, query, scope, before=None, **params):
        got = results(self, query, scope, before, **params)
        asked.append((query, params, got))
        return got

    monkeypatch.setattr(scenario.Visitor, "results", spy)
    _, folder, _ = go(monkeypatch, world, [visit(n, n, queries=["라떼"]) for n in range(4)])
    assert not live.rows(folder, "errors.csv")
    pages = [(q, p, got) for q, p, got in asked if "cursor" in p]
    assert len(pages) == len(live.rows(folder, "search_pages.csv")) == 4 * share
    clicks = [m["payload"] for m in sent if m["event_type"] == "search.result_clicked"]
    assert len(clicks) == 4
    # 두 번째 쪽에서 누른 것은 앞 쪽에 이어지는 순위다.
    assert all((click["rank"] > 20) == bool(share) for click in clicks)
    assert len({got["search_id"] for _, _, got in asked}) == 4
