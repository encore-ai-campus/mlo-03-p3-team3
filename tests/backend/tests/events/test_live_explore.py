"""피드 밖에서 하는 일(explore.py)이 화면과 같은 순서로 서비스에 닿는지."""

import time
from collections import Counter
from datetime import UTC, date, datetime, timedelta
from urllib.parse import unquote

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from tests.events.test_live_life import PLAN, living
from tests.events.test_live_simulator import go, live, scenario, visit, world  # noqa: F401
from tests.helpers import PASSWORD, signed_up
from tmi_sns.modules.accounts.models import Profile, User
from tmi_sns.modules.notifications.models import Notification
from tmi_sns.modules.posts.models import Comment
from tmi_sns.modules.search import autocomplete
from tmi_sns.modules.search import router as search
from tmi_sns.modules.social.models import Follow

explore = scenario.explore
SOCIAL = {"comments": 0, "post": False, "answer": 1, "topic": "카페", "casual": False}
CHANCES = [
    name for name, value in vars(explore).items() if name.isupper() and isinstance(value, float)
]


@pytest.fixture(autouse=True)
def calm(monkeypatch):
    """시험하는 행동만 일어나게 한다."""
    for name in CHANCES:
        monkeypatch.setattr(explore, name, 0)
    monkeypatch.setattr(explore, "BUZZ", explore.Buzz())
    monkeypatch.setitem(scenario.rules.ASSUMED, "follow", 0)
    # 검색어 집계는 관리자 DB에 있어 이 시험의 DB에는 없다.
    monkeypatch.setattr(autocomplete, "suggestions", lambda db, prefix: [])
    monkeypatch.setattr(search, "alternatives", lambda db, phrase: [])


def asked(monkeypatch):
    """보낸 요청을 순서대로 적는다."""
    out, send = [], live.Client.send

    def spy(self, name, method, path, body=None, more=None):
        got = send(self, name, method, path, body, more)
        out.append((name, method, path, body, more, got[0]))
        return got

    monkeypatch.setattr(live.Client, "send", spy)
    return out


def clean(folder):
    assert not live.rows(folder, "errors.csv")
    assert {row[2] for row in live.rows(folder, "requests.csv")} <= {"200", "201", "202", "204"}


def test_every_new_call_exists_in_the_service():
    from tmi_sns.main import app

    found = live.features.find(app.openapi())
    assert {"autocomplete", "suggestions", "interest_tags"} <= set(found)


def test_typing_asks_for_words_in_the_header(world, monkeypatch):  # noqa: F811
    calls = asked(monkeypatch)
    monkeypatch.setattr(explore, "PAUSE", 1)
    _, folder, _ = go(monkeypatch, world, [living([[1, 0]], queries=["동네 카페"], views=3)])
    clean(folder)
    typed = [
        unquote(more["X-Search-Prefix"]) for name, *_, more, _ in calls if name == "autocomplete"
    ]
    assert typed == ["동네", "동네 카", "동네 카페"]
    assert not any("%" in path for name, _, path, *_ in calls if name == "autocomplete")
    names = [name for name, *_ in calls]
    assert names.index("autocomplete") < names.index("search")


def test_offered_words_are_searched_once(world, monkeypatch):  # noqa: F811
    monkeypatch.setattr(explore, "PICK_FIX", 1)
    call = live.Client.call

    def answer(self, name, *args):
        got = call(self, name, *args)
        return (
            (200, {"items": [{"word": "라떼", "kind": "typo"}]}) if name == "corrections" else got
        )

    monkeypatch.setattr(live.Client, "call", answer)
    calls = asked(monkeypatch)
    monkeypatch.setattr(scenario, "SCOPES", {"all": 1})
    _, folder, _ = go(monkeypatch, world, [living([[1, 0]], queries=["라뗴없는말"], views=3)])
    clean(folder)
    searched = [path for name, _, path, *_ in calls if name == "search"]
    assert "scope=all" in searched[0] and len(searched) >= 2
    # 화면은 제안을 누를 때 한 번 더 묻는다. 고른 말은 다시 치지 않는다.
    assert [name for name, *_ in calls].count("corrections") == 2
    assert live.rows(folder, "suggested.csv") == [["T-1", "correction"]]
    last = max(n for n, (name, *_) in enumerate(calls) if name == "autocomplete")
    assert last < next(n for n, (name, *_) in enumerate(calls) if name == "corrections")


def test_alerts_are_read_answered_and_followed_back(world, engine, new_client, monkeypatch):  # noqa: F811
    for name in ("OPEN_ALERTS", "FOLLOW_BACK", "COME_BACK"):
        monkeypatch.setattr(explore, name, 1)
    first = visit(1, queries=[], views=1)
    go(monkeypatch, world, [first])
    handle = first["member"]["handle"]
    mine = new_client()
    login = {"email": first["member"]["email"], "password": PASSWORD}
    assert mine.post("/api/auth/login", json=login).status_code == 200
    post = mine.post("/api/posts", json={"title": "제목", "content": "내 글"}).json()["id"]
    fan = signed_up(new_client(), "fan")
    assert fan.post(f"/api/posts/{post}/comments", json={"content": "좋네요"}).status_code == 201
    assert fan.put(f"/api/users/{handle}/follow").status_code == 204
    later = []
    monkeypatch.setattr(live.life, "come_back", lambda v, now, _: later.append(v.pop("back")))
    calls = asked(monkeypatch)
    v = living([[1, 0]], id="T-2", views=1, social=dict(SOCIAL))
    _, folder, _ = go(monkeypatch, world, [v])
    clean(folder)
    assert Counter(row[1] for row in live.rows(folder, "alerts.csv")) == {"comment": 1, "follow": 1}
    order = [name for name, *_ in calls]
    assert (
        order.index("badge_alerts")
        < order.index("alerts")
        < order.index("following")
        < order.index("read_alerts")
    )
    with Session(engine) as db:
        me = db.scalar(select(User.id).where(User.handle == handle))
        unread = select(Notification).where(
            Notification.recipient_id == me, Notification.read_at.is_(None)
        )
        assert db.scalars(unread).all() == []
        assert db.scalar(select(Follow).where(Follow.follower_id == me)) is not None
        reply = db.scalar(select(Comment).where(Comment.author_id == me))
        assert reply.parent_id is not None
    # 반응을 받았으니 나중에 한 번 더 온다.
    assert len(later) == 1 and 20 * 60 <= later[0] <= 90 * 60


def test_old_alerts_do_not_open_the_panel(world, monkeypatch):  # noqa: F811
    monkeypatch.setattr(explore, "OPEN_ALERTS", 1)
    calls = asked(monkeypatch)
    v = living([[1, 0]], views=1)
    v["life"]["since"] = time.time() + 60
    go(monkeypatch, world, [v])
    assert "alerts" not in [name for name, *_ in calls]


@pytest.mark.parametrize(
    ("chance", "expected"),
    [
        ("TREND_TAG", {"trend_tags", "my_tags"}),
        ("POST_TAG", set()),
        ("AUTHOR", {"profile", "my_posts"}),
        ("SAVED", {"profile", "my_posts", "bookmarks"}),
    ],
)
def test_wandering_only_asks_what_the_screen_asks(world, monkeypatch, chance, expected):  # noqa: F811
    monkeypatch.setattr(explore, chance, 1)
    monkeypatch.setattr(explore, "PEOPLE_LIST", 1)
    monkeypatch.setitem(
        scenario.HABITS, "DAILY", scenario.HABITS["DAILY"]._replace(detail=1, skip=0)
    )
    calls = asked(monkeypatch)
    v = living([[1, 0]], views=2, type="DAILY")
    v["life"]["detail"] = 5
    _, folder, _ = go(monkeypatch, world, [v])
    clean(folder)
    assert expected <= {name for name, *_ in calls}


def test_own_comments_are_changed_or_removed(world, engine, monkeypatch):  # noqa: F811
    monkeypatch.setattr(explore, "FIX_COMMENT", 1)
    monkeypatch.setattr(scenario.rules, "ASSUMED", scenario.rules.ASSUMED | {"reply_share": 0})
    monkeypatch.setitem(scenario.HABITS, "TALKER", scenario.HABITS["TALKER"]._replace(skip=0))
    calls = asked(monkeypatch)
    v = living([[1, 0]], views=8, type="TALKER", social=SOCIAL | {"comments": 8})
    _, folder, _ = go(monkeypatch, world, [v])
    clean(folder)
    fixed = [body["content"] for name, _, _, body, *_ in calls if name == "fix_comment"]
    wrote = [body["content"] for name, _, _, body, *_ in calls if name == "comment"]
    assert (
        fixed
        and len(fixed) == len(wrote)
        and all(a != b for a, b in zip(fixed, wrote, strict=True))
    )
    with Session(engine) as db:
        assert set(fixed) <= set(db.scalars(select(Comment.content)))


def test_an_empty_bio_is_written_once(world, engine, monkeypatch):  # noqa: F811
    monkeypatch.setattr(explore, "WRITE_BIO", 1)
    visits = [living([[1, 0]], id=f"T-{n}", views=1) for n in range(2)]
    for v in visits:
        v["life"]["bio"] = "느리게 걷는 사람"
    calls = asked(monkeypatch)
    _, folder, _ = go(monkeypatch, world, visits)
    clean(folder)
    assert [name for name, *_ in calls].count("edit_profile") == 1
    with Session(engine) as db:
        assert (
            db.scalar(
                select(Profile.bio)
                .join(User, User.id == Profile.user_id)
                .where(User.handle == visits[0]["member"]["handle"])
            )
            == "느리게 걷는 사람"
        )


# ---- 다시 오기와 몰림 ----


def test_they_come_back_once_and_never_into_another_visit():
    noon = datetime(2027, 1, 4, 12, tzinfo=live.plan_day.KST).timestamp()
    v = living([[300, 0]], id="0104-P1-1", start=noon) | {"back": 3600}
    back = live.life.come_back(v, noon + 300, [v])
    assert back["id"] == "0104-P1-back" and back["start"] == noon + 3900 and back["queries"] == []
    again = back | {"back": 60}
    assert "back" not in v and live.life.come_back(again, noon + 9000, [v, back]) is None
    later = living([[300, 0]], id="0104-P1-2", start=noon + 4500)
    assert live.life.come_back(v | {"back": 3600}, noon + 300, [v, later]) is None
    night = noon + 11.9 * 3600
    assert live.life.come_back(v | {"back": 3600}, night, [v]) is None


def test_a_buzz_gathers_on_one_post_twice_a_day():
    buzz, found = explore.Buzz(), Counter()
    for minute in range(24 * 60):
        local = datetime(2027, 1, 4, minute // 60, minute % 60, tzinfo=live.plan_day.KST)
        now = local.astimezone(UTC)
        if window := buzz.window(now):
            found[window] += 1
            old = {"id": -2, "created_at": (now - timedelta(hours=2)).isoformat()}
            buzz.offer(now, [old, {"id": minute, "created_at": now.isoformat()}])
            assert buzz.hot(now, buzz.posts[window]) and not buzz.hot(now, -2)
    assert len(found) == 2 and all(9 <= count <= 11 for count in found.values())
    assert len(buzz.posts) == 2


def test_people_without_their_own_day_do_none_of_this(tmp_path):
    config = PLAN | {"days": {"2027-01-04": 40}, "night": {}}
    folder = live.dry_run(config, date(2027, 1, 4), tmp_path)
    names = {row[1] for row in live.rows(folder, "requests.csv")}
    new = {
        "autocomplete",
        "corrections",
        "alerts",
        "trend_tags",
        "tag_posts",
        "bookmarks",
        "fix_comment",
    }
    assert not names & new
    assert not live.rows(folder, "wander.csv")


def test_people_go_to_see_the_talked_about_post(world, monkeypatch):  # noqa: F811
    """최신 탭에 다녀와서 그 글을 오래 보고, 보던 탭으로 돌아온다. 한 번만 간다."""
    monkeypatch.setattr(explore, "BUZZ_JOIN", 1)
    monkeypatch.setattr(explore.Buzz, "window", lambda self, now, late=0: ("오늘", 0))
    calls = asked(monkeypatch)
    v = living([[60, 0]], views=5, tab="recommended")
    _, folder, _ = go(monkeypatch, world, [v])
    clean(folder)
    went = live.rows(folder, "buzz.csv")
    assert len(went) == 1 and went[0][3] == "0"
    events = [e for name, _, _, body, *_ in calls if name == "events" for e in body["events"]]
    seen = [e["payload"] for e in events if e["event_type"] == "post.exposed"]
    there = [p for p in seen if p["surface"] == "home_latest"]
    assert [str(p["post_id"]) for p in there][:1] == [went[0][2]]
    assert there[0]["visible_ms"] >= 5000
    assert seen[-1]["surface"] == "home_recommended"
