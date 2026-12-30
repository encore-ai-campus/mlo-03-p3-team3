"""가상 사용자의 30초 확인, 톡방의 공감과 사진 등, 회사 묶음을 실제 앱에 붙여 확인한다."""

import importlib
import json
import random
import time
from collections import Counter
from datetime import date, timedelta
from io import BytesIO

import pytest
from PIL import Image
from sqlalchemy import event, func, select
from sqlalchemy.orm import Session

from tests.events.test_live_simulator import (
    CONFIG,
    SATURDAY,
    go,
    live,
    persona,
    scenario,
    sent,  # noqa: F401
    visit,
    world,  # noqa: F401
)  # fmt: skip
from tmi_sns.core.config import settings
from tmi_sns.modules.chat.models import ChatMessage, ChatMessageReaction, ChatRoomMember
from tmi_sns.modules.posts.models import Post
from tmi_sns.modules.search import service as search

# 위의 test_live_simulator가 simulation/live를 경로에 넣는다.
talk = importlib.import_module("talk")
talks = importlib.import_module("talks")

EVERY = {"react": 1, "reply": 1, "sticker": 1, "photo": 1, "rejoin": 1}


# ---- 30초 확인 ----


def asked(folder) -> Counter:
    return Counter(
        row[1] for row in live.rows(folder, "requests.csv") if row[1].startswith("badge")
    )


def watch(tmp_path, **changes):
    """가짜 서비스로 방문 하나를 끝까지 돌린다."""
    log, clock = live.Log(tmp_path), live.VirtualClock(1_798_000_000)
    one = visit(1, views=40, **changes)
    client = live.FakeClient(clock, log, random.Random(3), one)
    begin = clock.now()
    scenario.Visitor(one, client, clock, log).run()
    return asked(tmp_path), (clock.now() - begin).total_seconds()


def test_badges_follow_the_screen(tmp_path):
    got, seconds = watch(tmp_path / "a", tab="latest", badges=True)
    assert got["badge_rooms"] == got["badge_alerts"]
    # 열 때 한 번, 그 뒤 30초마다. 응답을 기다리는 만큼은 늦어질 수 있다.
    assert seconds / 30 * 0.8 <= got["badge_rooms"] <= seconds / 30 + 2 and seconds > 120
    assert got["badge_feed"] == got["badge_rooms"] - 1  # 처음에는 아직 피드가 없다
    got, _ = watch(tmp_path / "b", tab="recommended", badges=True)
    assert got["badge_rooms"] > 1 and "badge_feed" not in got
    assert not watch(tmp_path / "c", tab="latest")[0]


def test_server_answers_badges(world, monkeypatch):  # noqa: F811
    def wait(self, ms):
        if self.badges_at:
            self.badges()
        self.clock.sleep(ms / 1000)

    monkeypatch.setattr(scenario.Visitor, "wait", wait)
    result, folder, _ = go(monkeypatch, world, [visit(1, tab="latest", badges=True, views=4)])
    assert result == "오늘 계획을 마침"
    rows = [row for row in live.rows(folder, "requests.csv") if row[1].startswith("badge")]
    assert {row[1] for row in rows} == {"badge_rooms", "badge_alerts", "badge_feed"}
    assert {row[2] for row in rows} == {"200"}
    assert "badge_alerts" in live.report(folder)


# ---- 톡방 ----


@pytest.fixture
def room_lock():
    """운영의 MariaDB처럼, 방을 잠그고 읽을 때부터 커밋할 때까지 다른 쓰기를 기다리게 한다.

    SQLite는 FOR UPDATE를 무시한다. 그러면 사진을 저장하는 사이 온 메시지와 번호가 겹친다.
    """

    def lock(state) -> None:
        if state.is_select and state.statement._for_update_arg is not None:
            connection = state.session.connection(state.bind_arguments).connection
            if not connection.in_transaction:
                connection.execute("BEGIN IMMEDIATE")

    event.listen(Session, "do_orm_execute", lock)
    yield
    event.remove(Session, "do_orm_execute", lock)


@pytest.fixture
def chatting(world, room_lock, monkeypatch, tmp_path):  # noqa: F811
    """이야기가 있는 다섯 명 방. 하루치를 돌리는 함수를 준다."""
    config, root = world
    lines = [{"who": n % 5, "text": f"{n}번째 말"} for n in range(6)]
    room = {
        "key": "group-0", "kind": "group", "title": "다섯", "casual": True,
        "people": [f"P{n}" for n in range(5)],
        "talks": [{"id": f"group-0-{n}", "lines": lines} for n in range(1, 4)],
    }  # fmt: skip
    phrases, photos, store = (tmp_path / name for name in ("phrases", "photos", "chat-store"))
    for folder in (phrases, photos, store):
        folder.mkdir()
    (phrases / "rooms.jsonl").write_text(json.dumps(room, ensure_ascii=False) + "\n", "utf-8")
    picture = BytesIO()
    Image.effect_noise((900, 700), 60).convert("RGB").save(picture, "PNG")
    (photos / "one.png").write_bytes(picture.getvalue())
    monkeypatch.setattr(settings, "chat_media_root", str(store))
    people = [persona(n) for n in range(5)]
    monkeypatch.setattr(live, "PHRASES", phrases)
    monkeypatch.setattr(live.plan_day, "load", lambda *_: people)
    real, keep = live.plan_talks, live.TalkManager.__init__
    monkeypatch.setattr(live, "plan_talks", lambda *a: [t | {"start": 0} for t in real(*a)])
    monkeypatch.setattr(talks, "LATE", 10**10)

    def fast(self, *args):
        keep(self, *args)
        self.pace, self.typing = lambda rng: 0.01, lambda *_: 0.0

    monkeypatch.setattr(live.TalkManager, "__init__", fast)
    today = live.datetime.now(live.plan_day.KST).date().isoformat()

    def day(extras):
        conf = {"groups": [5], "extras": extras, "photos": str(photos)}
        full = config | {"talks": conf, "days": {today: 5}}
        visits = [visit(n + time.time_ns() % 10**9, n, views=3, queries=[]) for n in range(5)]
        _, folder, _ = go(monkeypatch, (full, root), visits)
        (folder / "claimed.txt").unlink()
        return folder

    return day


def test_every_extra_is_kept_by_the_server(chatting, engine):
    folder = chatting(EVERY)
    assert not (folder / "errors.csv").exists(), (folder / "errors.csv").read_text("utf-8")
    assert [row[8] for row in live.rows(folder, "talks.csv")] == ["ok"], (
        folder / "talk_errors.csv"
    ).read_text("utf-8")
    [row] = live.rows(folder, "talk_extras.csv")
    reacted, replied, stickers, photos, rejoined = map(int, row[1:])
    assert (reacted, replied, photos, rejoined) == (5, 5, 1, 1)
    with Session(engine) as db:
        said = db.scalars(select(ChatMessage).order_by(ChatMessage.seq)).all()
        assert db.scalar(select(func.count()).select_from(ChatMessageReaction)) == reacted
        assert sum(m.reply_to_id is not None for m in said) == replied
        assert sum(m.body in talk.STICKERS for m in said) == stickers
        assert [m.message_type for m in said if m.message_type in ("image", "left")] == [
            "image",
            "left",
        ]
        # 나갔던 사람까지 모두 다시 들어와 있다.
        assert set(db.scalars(select(ChatRoomMember.state))) == {"joined"}
    assert "공감 5번, 답장 5번" in live.report(folder)


def test_extras_are_off_by_default(chatting, engine):
    folder = chatting(None)
    assert not (folder / "talk_extras.csv").exists()
    with Session(engine) as db:
        assert db.scalar(select(func.count()).select_from(ChatMessageReaction)) == 0
        kinds = set(db.scalars(select(ChatMessage.message_type)))
    assert not kinds & {"image", "left"}


def test_someone_left_behind_is_invited_again(chatting, engine, monkeypatch):
    """나간 뒤 다시 초대하지 못하고 꺼져도, 다음 대화 전에 돌아온다."""
    back = talks.TalkManager.bring_back

    def broken(self, *_):
        raise ConnectionError("꺼짐")

    monkeypatch.setattr(talks.TalkManager, "bring_back", broken)
    folder = chatting({"rejoin": 1})
    assert live.rows(folder, "talk_errors.csv")[0][2] == "rejoin=1"
    states = select(ChatRoomMember.state)
    with Session(engine) as db:
        assert Counter(db.scalars(states)) == {"joined": 4, "left": 1}
    monkeypatch.setattr(talks.TalkManager, "bring_back", back)
    folder = chatting({"rejoin": 0})
    assert [row[8] for row in live.rows(folder, "talks.csv")] == ["bad", "ok"]
    with Session(engine) as db:
        assert Counter(db.scalars(states)) == {"joined": 5}


def test_checker_finds_lost_extras():
    def message(seq, body, request_id, reply_to=None):
        return {
            "id": seq, "seq": seq, "body": body, "client_request_id": request_id,
            "sender": {"handle": "a"}, "reply_to": reply_to,
            "created_at": f"2026-12-30T00:00:0{seq}Z",
        }  # fmt: skip

    stored = [message(1, talk.numbered("응", 1), "r1"), message(2, "❓", "r2")]
    page = {"items": stored, "has_more": False}
    talker = talk.Talker("a", 1, lambda *_: (200, page), "ws://x", "")
    talker.sent.append(talk.Sent("a", "r1", 0, 0, reply_to=9))
    talker.screen = {m["seq"]: m for m in stored}
    result = talk.Result(1, 1)
    talk.check([talker], result, ["r2", "r3"])
    assert result.errors == {"reply": 1, "sticker": 1}


# ---- 회사 묶음 ----


FIRMS = {"advertisers.json": "2026-12-28", "advertisers.next10.json": "2026-12-30"}


def firm_visits(day: date, monkeypatch) -> list[dict]:
    monkeypatch.setattr(live.plan_day, "load", lambda _: [persona(n) for n in range(60)])
    config = CONFIG | {"days": {day.isoformat(): 3}, "companies": FIRMS}
    return [v for v in live.day_plan(config, day) if v["account"] >= live.COMPANY_ACCOUNT]


def test_each_group_of_companies_starts_on_its_own_day(monkeypatch):
    said, days = Counter(), [date(2026, 12, 28) + timedelta(n) for n in range(7)]
    for day in days:
        visits = firm_visits(day, monkeypatch)
        firms = {v["account"]: v["member"]["handle"] for v in visits}
        assert len(firms) == len(set(firms.values())) == (5 if day < date(2026, 12, 30) else 15)
        assert len({v["id"] for v in visits}) == len(visits) == 4 * len(firms)
        for v in visits:
            if "say" in v:
                said[v["member"]["handle"], v["say"]["title"]] += 1
    assert set(said.values()) == {1}
    here = live.Path(live.__file__)
    ready = [
        (row["handle"], post["title"])
        for name in FIRMS
        for row in json.loads(here.with_name(name).read_text("utf-8"))
        for post in row["posts"]
    ]
    assert set(ready) == set(said)


def test_new_companies_write_for_real(world, engine, monkeypatch):  # noqa: F811
    day = date(2026, 12, 31)
    writing = [
        v | {"start": time.time(), "views": 3} for v in firm_visits(day, monkeypatch) if "say" in v
    ]
    assert len(writing) >= 10
    result, folder, _ = go(monkeypatch, world, writing)
    assert result == "오늘 계획을 마침" and not live.rows(folder, "errors.csv")
    with Session(engine) as db:
        assert {v["say"]["title"] for v in writing} <= set(db.scalars(select(Post.title)))


def test_shipped_config_is_ready_but_does_nothing():
    here = live.Path(live.__file__)
    config = live.load_config(here.with_name("config.example.json"))
    assert config["days"] == {} and live.day_plan(config, SATURDAY) == []
    assert config["badges"] and config["talks"]["extras"] and config["companies"] == FIRMS
    talks.check_config(config["talks"])


# ---- 배포된 기능만 켜기 ----


def test_only_deployed_features_are_used(world, monkeypatch):  # noqa: F811
    config, _ = world
    assert live.abilities(config) == ["search_click", "not_interested", "started_at", "question"]
    assert live.abilities(config | {"off": ["question"]}) == [
        "search_click",
        "not_interested",
        "started_at",
    ]
    with pytest.raises(SystemExit):
        live.abilities(config | {"off": ["없는 기능"]})
    old = {"components": {"schemas": {"ReactionSet": {"enum": ["heart", "like"]}}}}
    assert live.features.find(old) == live.features.find(None) == []
    assert live.abilities(config | {"port": 1}) == []  # 읽지 못하면 새 기능 없이 돈다


@pytest.fixture
def searched(monkeypatch) -> list[tuple[str, dict]]:
    """서버가 스스로 남긴 검색 기록. 화면이 보낸 행동(sent)과 다른 길로 나간다."""
    out, real = [], search.log_event

    def log_event(kind, about, number, payload, **more):
        out.append((kind, dict(payload)))
        return real(kind, about, number, payload, **more)

    monkeypatch.setattr(search, "log_event", log_event)
    monkeypatch.setattr(scenario, "OPEN_RESULT", 1.0)
    monkeypatch.setattr(scenario, "REFINE", 1.0)
    # 여기서는 첫 쪽의 검색·정렬 변경만 센다. 다음 쪽은 test_live_groups에서 따로 검증한다.
    monkeypatch.setattr(scenario, "NEXT_PAGE", 0.0)
    return out


def test_search_clicks_reach_the_server(world, sent, searched, monkeypatch):  # noqa: F811
    monkeypatch.setattr(settings, "impression_signing_key", "k" * 32)
    visits = [visit(n, n, views=3, queries=["라떼"]) for n in range(4)]
    result, folder, _ = go(monkeypatch, world, visits)
    assert result == "오늘 계획을 마침" and not live.rows(folder, "errors.csv")
    clicks = [m["payload"] for m in sent if m["event_type"] == "search.result_clicked"]
    assert Counter(kind for kind, _ in searched) == {
        "search.completed": 4,
        "search.refined": 4,
        "search.served": 8,
    }
    assert len(clicks) == 4
    assert {row["search_id"] for row in clicks} == {str(row["search_id"]) for _, row in searched}
    assert sum(int(row[3]) for row in live.rows(folder, "batches.csv")) == 0


def test_old_service_gets_no_new_events(world, sent, searched, monkeypatch):  # noqa: F811
    monkeypatch.setattr(live, "abilities", lambda _: [])
    go(monkeypatch, world, [visit(1, views=3, queries=["라떼"])])
    assert [kind for kind, _ in searched] == ["search.completed", "search.served"]
    assert "search.result_clicked" not in {message["event_type"] for message in sent}
