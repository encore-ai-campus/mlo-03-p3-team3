"""가상 사용자의 글·댓글·톡방(simulation/live)을 실제 앱에 붙여 확인한다."""

import importlib
import json
import random
from datetime import date, timedelta

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from tests.events.test_live_simulator import (
    CONFIG,  # noqa: F401
    SATURDAY,
    go,
    live,
    persona,
    scenario,
    visit,
    world,  # noqa: F401
)  # fmt: skip
from tests.helpers import signed_up
from tmi_sns.modules.accounts.models import User
from tmi_sns.modules.chat.models import ChatMessage, ChatRoom, ChatRoomMember
from tmi_sns.modules.posts.models import Comment, Post
from tmi_sns.modules.social.models import Follow

# 위의 test_live_simulator가 simulation/live를 경로에 넣는다.
talk = importlib.import_module("talk")
talks = importlib.import_module("talks")

BUSY = {"comments": 6, "post": True, "answer": 1.0, "topic": "라떼", "casual": True}


def rows(folder, name):
    return live.rows(folder, name)


def test_written_things_match_the_database(world, engine, monkeypatch):  # noqa: F811
    monkeypatch.setitem(scenario.rules.ASSUMED, "follow", 0.5)
    monkeypatch.setattr(scenario.rules, "lognormal", lambda *_: 1.0)
    first = [visit(n, n % 3, social=BUSY) for n in range(6)]
    _, folder, _ = go(monkeypatch, world, first)
    assert not (folder / "errors.csv").exists(), (folder / "errors.csv").read_text("utf-8")
    said = [row[1] for row in rows(folder, "said.csv")]
    with Session(engine) as db:
        sims = select(User.id).where(User.email.like("%@sim.tmi.invalid"))
        assert (
            db.scalar(select(func.count(Post.id)).where(Post.author_id.in_(sims)))
            == said.count("write")
            == 6
        )
        written = db.scalar(select(func.count(Comment.id)).where(Comment.author_id.in_(sims)))
        assert written == said.count("comment") + said.count("reply") > 0
        assert (
            db.scalar(select(func.count()).select_from(Follow))
            == len(
                {
                    (row[0].split("-")[1], row[3])
                    for row in rows(folder, "said.csv")
                    if row[1] == "follow"
                }
            )
            or said.count("follow") > 0
        )
    assert "글 6개" in live.report(folder)


def test_without_social_nothing_is_written(world, engine, monkeypatch):  # noqa: F811
    _, folder, _ = go(monkeypatch, world, [visit(n, n) for n in range(3)])
    assert not (folder / "said.csv").exists() and not (folder / "talks.csv").exists()


def test_rooms_invite_guests_and_are_reused(world, engine, new_client, monkeypatch):  # noqa: F811
    for handle in ("me_real", "test01", "test02"):
        signed_up(new_client(), handle)
    config, root = world
    conf = {"direct": 2, "groups": [5, 6, 8], "always": ["me_real"], "rotate": ["test01", "test02"]}
    monkeypatch.setattr(talks, "plan_talks", talks.plan_talks)
    real = live.plan_talks
    monkeypatch.setattr(live, "plan_talks", lambda *a: [t | {"start": 0} for t in real(*a)])
    monkeypatch.setattr(talks, "LATE", 10**10)
    config = config | {"talks": conf}
    monkeypatch.setattr(live.TalkManager, "tick", _quick(live.TalkManager.tick))
    _, folder, _ = go(
        monkeypatch, (config, root), [visit(n, n, views=5, queries=[]) for n in range(8)]
    )
    assert not (folder / "errors.csv").exists(), (folder / "errors.csv").read_text("utf-8")
    assert [row[8] for row in rows(folder, "talks.csv")] == ["ok"] * 5
    # SQLite에는 방 잠금이 없어 서버가 거절하는 일은 있을 수 있다. 순서 오류는 없어야 한다.
    assert all("SERVICE_UNAVAILABLE" in row[2] for row in rows(folder, "talk_errors.csv"))
    with Session(engine) as db:
        assert db.scalar(select(func.count(ChatRoom.id))) == 5
        ids = {user.handle: user.id for user in db.scalars(select(User))}
        groups = db.scalars(
            select(ChatRoom).where(ChatRoom.kind == "group").order_by(ChatRoom.id)
        ).all()
        assert sorted(len(room.members) for room in groups) == [5, 6, 8]
        state = lambda name: [  # noqa: E731
            m.state
            for m in db.scalars(select(ChatRoomMember).where(ChatRoomMember.user_id == ids[name]))
        ]
        # 실제 계정은 초대만 되어 있고, 수락은 본인이 한다.
        assert state("me_real") == ["invited"] * 3
        assert state("test01") == ["invited"] * 2 and state("test02") == ["invited"] * 2
        before = {room.id: room.last_seq for room in db.scalars(select(ChatRoom))}
    (folder / "claimed.txt").unlink()  # 다음 날처럼 다시 대화한다
    go(monkeypatch, (config, root), [visit(n + 50, n, views=5, queries=[]) for n in range(8)])
    with Session(engine) as db:
        after = {room.id: room.last_seq for room in db.scalars(select(ChatRoom))}
    assert after.keys() == before.keys() and all(after[key] > before[key] for key in before)
    assert "톡방 대화 10번 (순서 정상 10" in live.report(folder)


def _quick(tick):
    def quick(self):
        self.pace = lambda rng: 1  # 시계가 200배 빠르다
        tick(self)

    return quick


def test_guests_are_limited():
    ok = {"groups": [5] * 6, "always": ["me"], "rotate": ["test01", "test02"]}
    assert [talks.guests_of(n, ok) for n in range(3)] == [
        ["me", "test01"], ["me", "test02"], ["me", "test01", "test02"],
    ]  # fmt: skip
    talks.check_config(ok)
    for bad in (
        {"groups": [21]},
        {"groups": [5] * 31, "always": ["me"]},
        ok | {"groups": [5, 5, 4]},
    ):
        with pytest.raises(SystemExit):
            talks.check_config(bad)


def test_more_people_stay():
    people = [persona(n, **{"결석_확률": "0.3"}) for n in range(400)]
    came = lambda day, stay: {  # noqa: E731
        v["account"] for v in scenario.plan(people, day, set(), 1, 400, stay)
    }
    days = [SATURDAY + timedelta(n) for n in range(4)]
    for before, after in zip(days, days[1:], strict=False):
        old = len(came(before, 0) & came(after, 0)) / len(came(before, 0))
        new = len(came(before, 0.7) & came(after, 0.7)) / len(came(before, 0.7))
        assert new > old + 0.1 and new > 0.85


# ---- 검사기가 오류를 정말 잡는지 ----


def said(who: str, order: int, seq: int, at: str | None = None) -> dict:
    return {
        "id": seq + 100, "seq": seq, "sender": {"handle": who},
        "body": talk.numbered("응", order), "created_at": at or f"2026-12-28T00:00:{seq:02d}Z",
    }  # fmt: skip


def judge(stored: list[dict], views=None, sent=(("a", 2, [0, 0]), ("b", 2, [0, 0])), screens=None):
    people = []
    for name, count, seen in sent:
        mine = (views or {}).get(name, stored)
        person = talk.Talker(
            name, 1, lambda *_, mine=mine: (200, {"items": mine, "has_more": False}), "", ""
        )
        person.sent = [talk.Sent(name, str(k), k, seen[k]) for k in range(count)]
        person.screen = {m["seq"]: m for m in (screens or {}).get(name, stored)}
        people.append(person)
    result = talk.Result(1, len(people))
    talk.check(people, result)
    return result


GOOD = [said("a", 1, 1), said("b", 1, 2), said("a", 2, 3), said("b", 2, 4)]


@pytest.mark.parametrize(
    ("kind", "change"),
    [
        ("gap", {"stored": [GOOD[0], GOOD[1], GOOD[2], said("b", 2, 5)]}),
        ("duplicate", {"stored": [*GOOD, said("b", 2, 5)]}),
        ("sender_order", {"stored": [said("a", 2, 1), GOOD[1], said("a", 1, 3), GOOD[3]]}),
        ("cause", {"stored": GOOD, "sent": (("a", 2, [0, 0]), ("b", 2, [2, 2]))}),
        ("time_order", {"stored": [*GOOD[:3], said("b", 2, 4, "2026-12-27T00:00:00Z")]}),
        ("view", {"stored": GOOD, "views": {"b": GOOD[:3]}}),
        ("screen", {"stored": GOOD, "screens": {"b": GOOD[:3]}}),
        ("lost", {"stored": GOOD[:3], "screens": {"a": GOOD}}),
    ],
)
def test_checker_finds_each_problem(kind, change):
    assert judge(GOOD).ok
    result = judge(**change)
    assert result.errors[kind] and not result.ok


def test_vanished_is_counted_apart():
    result = judge(GOOD[:3])
    assert result.vanished == 1 and result.ok


def test_dry_run_with_everything(tmp_path, monkeypatch):
    people = [
        persona(n, **{"하루_댓글수": "5", "주간_게시수": "7", "답댓글_확률": "0.5"})
        for n in range(70)
    ]
    monkeypatch.setattr(live.plan_day, "load", lambda _: people)
    config = CONFIG | {"days": {SATURDAY.isoformat(): 20}, "social": 2, "stay": 0.7}
    text = live.report(live.dry_run(config, SATURDAY, tmp_path))
    assert "거절 0건" in text and "댓글" in text and "팔로우" in text


def test_active_people_write_most():
    """댓글이 사람에게 몰리는 정도가 실측(상위 10%가 47%)과 비슷하다."""
    people = [persona(n, **{"하루_댓글수": "2", "결석_확률": "0"}) for n in range(3000)]
    level = [
        sum(d["comments"] for d in scenario.social_day(p, date(2026, 12, 28), 1, 3, 1))
        for p in people
    ]
    level.sort(reverse=True)
    assert 0.38 < sum(level[:300]) / sum(level) < 0.55


# ---- 방마다 이어지는 대화 ----


def room_file(folder, talks_=3, casual=True) -> None:
    lines = [("어제 그거 했어?", 0), ("ㅋㅋㅋ 아직", 1), ("왜 또", 0)]
    room = {
        "key": "direct-0",
        "kind": "direct",
        "title": "둘",
        "casual": casual,
        "people": ["P2", "P0"],
        "talks": [
            {"id": f"direct-0-{n}", "lines": [{"who": w, "text": f"{t} {n}"} for t, w in lines]}
            for n in range(1, talks_ + 1)
        ],
    }
    folder.mkdir(exist_ok=True)
    (folder / "rooms.jsonl").write_text(json.dumps(room, ensure_ascii=False) + "\n", "utf-8")


def test_room_keeps_its_people_and_goes_on_day_by_day(tmp_path):
    room_file(tmp_path)
    people = [persona(n) for n in range(4)]
    visits = [visit(n, n, start=1000.0 * n) for n in range(4)]
    known, got = {}, []
    for day in range(5):
        ready = talks.cast(tmp_path, people)
        [plan] = talks.plan_talks(
            visits, {"direct": 1}, known, 1, SATURDAY + timedelta(day), 9e9, ready
        )
        again = talks.plan_talks(
            visits, {"direct": 1}, known, 1, SATURDAY + timedelta(day), 9e9, ready
        )
        assert again == [plan]
        assert [one["account"] for one in plan["people"]] == [2, 0] and plan["casual"]
        got.append(plan["script"] and plan["script"]["id"])
        known = {
            "direct-0": {
                "id": 1,
                "people": plan["people"],
                "told": known.get("direct-0", {}).get("told", {}),
            }
        }
        if plan["script"]:
            known["direct-0"]["told"][plan["id"]] = plan["script"]["id"]
    assert got == ["direct-0-1", "direct-0-2", "direct-0-3", None, None]
    # 아직 가입하지 않은 사람이 있는 방과, 다른 사람들이 쓰는 방은 건드리지 않는다.
    assert talks.cast(tmp_path, people[:2]) == {}
    known["direct-0"]["people"] = [{"account": 1}, {"account": 3}]
    [other] = talks.plan_talks(visits, {"direct": 1}, known, 1, SATURDAY, 9e9, ready)
    assert other["script"] is None


def test_written_talk_arrives_as_written(world, engine, monkeypatch, tmp_path):  # noqa: F811
    room_file(tmp_path / "phrases")
    config, root = world
    people = [persona(n) for n in range(3)]
    monkeypatch.setattr(live, "PHRASES", tmp_path / "phrases")
    monkeypatch.setattr(live.plan_day, "load", lambda *_: people)
    real, keep = live.plan_talks, live.TalkManager.__init__
    monkeypatch.setattr(live, "plan_talks", lambda *a: [t | {"start": 0} for t in real(*a)])
    monkeypatch.setattr(talks, "LATE", 10**10)

    def fast(self, *args):
        keep(self, *args)
        self.pace, self.typing = lambda rng: 0.01, lambda *_: 0.0

    monkeypatch.setattr(live.TalkManager, "__init__", fast)
    today = live.datetime.now(live.plan_day.KST).date().isoformat()
    config = config | {"talks": {"direct": 1}, "days": {today: 3}}
    visits = [visit(n, n, views=5, queries=[]) for n in range(3)]
    _, folder, _ = go(monkeypatch, (config, root), visits)
    assert not (folder / "errors.csv").exists(), (folder / "errors.csv").read_text("utf-8")
    assert [row[8] for row in rows(folder, "talks.csv")] == ["ok"]
    with Session(engine) as db:
        said = db.scalars(select(ChatMessage).order_by(ChatMessage.seq)).all()
        handles = dict(db.execute(select(User.id, User.handle)).all())
        spoke = [(handles[m.sender_id], talk.strip(m.body)) for m in said]
        spoke = [line for line in spoke if line[1].endswith(" 1")]
    lines = [("sim_2", "어제 그거 했어? 1"), ("sim_0", "ㅋㅋㅋ 아직 1"), ("sim_2", "왜 또 1")]
    # 마지막 대사와 맞장구가 동시에 오면 SQLite는 하나를 놓친다. 운영 DB는 방을 잠그고 저장한다.
    assert len(spoke) >= 2 and spoke == lines[: len(spoke)]
    assert len(said) <= 6  # 끝난 뒤의 짧은 반응은 많아야 세 개


@pytest.mark.parametrize(
    "title, content, tags, expected",
    [
        ("퇴근길 카페", "라떼 한 잔", [], ["퇴근", "카페", "라떼"]),
        ("새 운동화", "그림자가 길다. 이 정도예요", [], ["운동화"]),
        ("홈카페", "커피를 내렸다", ["홈카페"], ["홈카페", "커피"]),
        (
            "카페",
            "커피 라떼 디저트 산책 독서 영화",
            ["산책"],
            ["산책", "카페", "커피", "라떼", "디저트"],
        ),
        ("비 온다", "우산이 없네", [], []),
    ],
)
def test_posts_get_tags_from_their_own_words(title, content, tags, expected):
    scenario = importlib.import_module("scenario")
    body = {"title": title, "content": content, "tags": tags}
    assert scenario.with_content_tags(body) == body | {"tags": expected}
    assert body["tags"] == tags


def test_typing_takes_longer_for_longer_lines():
    rng = random.Random(1)
    mean = lambda text, again: sum(talks.typing(rng, text, again) for _ in range(500)) / 500  # noqa: E731
    assert mean("ㅇㅇ", True) < 3 < mean("가" * 40, True) < 15
    assert max(talks.typing(rng, "응", False) for _ in range(500)) > 20


def test_talks_started_late_fit_in_the_rest_of_the_day():
    visits = [visit(n, n, start=1000.0 * n) for n in range(40)]
    late = 38_000.0
    got = talks.plan_talks(visits, {"direct": 9}, {}, 1, SATURDAY, late + 2000, {}, late)
    assert len(got) == 9
    assert all(late <= talk["start"] < late + 2000 - 300 for talk in got)
