"""가상 사용자 실행기(simulation/live)를 실제 앱에 붙여 확인한다."""

import json
import random
import socket
import sys
import threading
import time
from collections import Counter
from datetime import UTC, date, datetime
from pathlib import Path

import pytest
import uvicorn
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from tests.helpers import PASSWORD, signed_up
from tmi_sns.common import event_log
from tmi_sns.main import app
from tmi_sns.modules.accounts.models import User
from tmi_sns.modules.events import service
from tmi_sns.modules.events.models import EventOutbox
from tmi_sns.modules.posts.models import Post

sys.path.insert(0, str(Path(__file__).resolve().parents[4] / "simulation/live"))
import prepare  # noqa: E402

prepare.make()  # 회원 표는 저장소에 없다
import live  # noqa: E402
import scenario  # noqa: E402

CHRISTMAS, SATURDAY = date(2026, 12, 25), date(2026, 12, 26)
CONFIG = {
    "name": "localhost",
    "address": "127.0.0.1",
    "port": 0,
    "plain_http": True,
    "days": {},
    "until": "2100-01-01T00:00:00+09:00",
    "holidays": ["2026-12-25"],
    "seed": 1,
    "max_visits": 5,
    "max_requests_per_second": 500,
    "logins_per_second": 500,
    "starts_per_second": 500,
    "stop_fail_ratio": 0.05,
    "stop_p95_ms": 60_000,
}


def persona(number: int, **changes) -> dict:
    return {
        "persona_id": f"P{number}",
        "핸들": f"sim_{number}",
        "닉네임": f"가상 {number}",
        "활동_유형": list(scenario.HABITS)[number % 6],
        "관심사_클러스터": "CAFE",
        "활동_요일_cron": "1-5",
        "쉬는날_요일_cron": "0,6",
        "활동창": "07:30-08:30",
        "쉬는날_창": "10:00-12:00",
        "쉬는날_활동배율": "0.3",
        "결석_확률": "0",
        "시각_흔들기_분": "10",
        "하루_검색수": "3",
    } | changes


class FastTime:
    """time 모듈에서 sleep만 없앤다."""

    sleep = staticmethod(lambda _: None)

    def __getattr__(self, name):
        return getattr(time, name)


def visit(number: int, account: int = 0, **changes) -> dict:
    return {
        "id": f"T-{number}",
        "account": account,
        "member": scenario.member(persona(account)),
        "join": False,
        "start": time.time(),
        "type": list(scenario.HABITS)[number % 6],
        "interest": "CAFE",
        "device": "mobile",
        "tab": "recommended",
        "views": 12,
        "queries": ["라떼", "없는말zzq"],
    } | changes


@pytest.fixture
def sent(monkeypatch) -> list[dict]:
    """앱이 Kafka로 보냈을 행동 메시지."""
    out: list[dict] = []
    checked = service.publish  # conftest가 형식을 검사한다

    def publish(message, key):
        out.append(message)
        return checked(message, key)

    monkeypatch.setattr(service, "publish", publish)
    return out


@pytest.fixture
def world(engine, new_client, tmp_path, monkeypatch):
    """글 25개가 있는 진짜 서버."""
    monkeypatch.setattr("tmi_sns.modules.posts.router.POST_CREATE_LIMIT", 100)
    writer = signed_up(new_client(), "writer")
    for n in range(25):
        body = {"title": f"라떼 {n}", "content": "동네 카페에서 마신 라떼 " * (n % 5 + 1)}
        assert writer.post("/api/posts", json=body).status_code == 201
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, port=port, log_level="error"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    while not server.started:
        time.sleep(0.02)
    # 머무는 시간만 200배로 줄인다. 시각은 진짜라 서버의 시각 검사는 그대로 거친다.
    sleep = live.RealClock.sleep
    monkeypatch.setattr(live.RealClock, "sleep", lambda self, s: sleep(self, s / 200))
    monkeypatch.setattr(scenario.Visitor, "wait", lambda self, ms: self.clock.sleep(ms / 1000))
    yield CONFIG | {"port": port}, tmp_path
    server.should_exit = True
    thread.join(10)


def go(monkeypatch, world, visits, password=PASSWORD) -> tuple[str, Path, live.Stopper]:
    config, root = world
    monkeypatch.setattr(live, "day_plan", lambda *_: visits)
    stopper = live.Stopper(root)
    result = live.run(config, root, password, stopper)
    return result, root / "state" / datetime.now(live.plan_day.KST).date().isoformat(), stopper


# ---- 계획 ----


def test_plan_is_repeatable_and_follows_holidays():
    people = [persona(n) for n in range(300)]
    holidays = {CHRISTMAS}
    rest = scenario.plan(people, CHRISTMAS, holidays, 1)
    assert rest == scenario.plan(people, CHRISTMAS, holidays, 1)
    plain = scenario.plan(people, CHRISTMAS, set(), 1)
    hour = lambda v: datetime.fromtimestamp(v["start"], live.plan_day.KST).hour  # noqa: E731
    # 공휴일이면 출근길 봉우리가 사라지고, 글 보기와 검색이 함께 늘어난다.
    assert not [v for v in rest if hour(v) < 9]
    assert [v for v in plain if hour(v) < 9]
    for size in (lambda v: v["views"], lambda v: len(v["queries"])):
        assert 1.15 < sum(map(size, rest)) / sum(map(size, plain)) < 1.45
    assert {18, 19, 20} <= {hour(v) for v in rest}


def test_newcomers_grow_every_day(monkeypatch):
    monkeypatch.setattr(
        live.plan_day, "load", lambda _: [persona(n, **{"결석_확률": "0.3"}) for n in range(700)]
    )
    days = {"2026-12-25": 150, "2026-12-26": 350, "2026-12-27": 600}
    joined, visitors = [], []
    for text in days:
        visits = live.day_plan(CONFIG | {"days": days}, date.fromisoformat(text))
        joined.append({v["account"] for v in visits if v["join"]})
        visitors.append(len({v["account"] for v in visits}))
        first = {}
        for v in visits:
            first.setdefault(v["account"], v)
        assert all(first[account]["join"] for account in joined[-1])
    # 가입하기로 한 사람은 빠지지 않고, 하루씩 겹치지 않는다.
    assert [len(day) for day in joined] == [150, 200, 250]
    assert set.union(*joined) == set(range(600))
    assert visitors[0] < visitors[1] < visitors[2]


def test_shift_workers_keep_working_on_holidays():
    worker = persona(1, **{"활동_요일_cron": "2-6", "쉬는날_요일_cron": "0,1"})
    assert scenario.day_kind(worker, CHRISTMAS, {CHRISTMAS}) == "active"
    assert scenario.day_kind(persona(1), CHRISTMAS, {CHRISTMAS}) == "rest"


def test_visits_of_one_person_are_apart():
    by_person: dict[int, list[float]] = {}
    for v in scenario.plan([persona(n) for n in range(200)], SATURDAY, set(), 1):
        by_person.setdefault(v["account"], []).append(v["start"])
    gaps = [
        b - a for starts in by_person.values() for a, b in zip(starts, starts[1:], strict=False)
    ]
    assert gaps and min(gaps) > 29 * 60


# ---- 진짜 서버 ----


def test_server_accepts_everything(world, engine, sent, monkeypatch):
    visits = [visit(n, n % 3) for n in range(9)]
    result, folder, _ = go(monkeypatch, world, visits)
    assert result == "오늘 계획을 마침"
    assert not (folder / "errors.csv").exists(), (folder / "errors.csv").read_text("utf-8")
    assert {row[4] for row in live.rows(folder, "visits.csv")} == {"done"}
    # 거절도 실패도 없고, 보낸 것과 서버가 받은 것이 같다.
    assert {row[3] for row in live.rows(folder, "batches.csv")} == {"0"}
    assert {row[2] for row in live.rows(folder, "requests.csv")} <= {"200", "201", "202", "204"}
    activity = [m for m in sent if m["event_type"].startswith(("post.", "video."))]
    noted = {row[0] for row in live.rows(folder, "events.jsonl.sent.csv")}
    assert noted == {m["event_id"] for m in activity} and len(noted) == len(activity) > 100
    assert all(m["session_id"].startswith("feed0257") for m in activity)
    assert all(m["payload"]["user_id"] for m in activity)
    # 가입은 사람마다 한 번, 좋아요는 기록과 DB가 같다.
    names = Counter(row[1] for row in live.rows(folder, "requests.csv"))
    assert names["signup"] == 3 and not names["login"] and names["search"] >= 18
    touches = Counter(row[1] for row in live.rows(folder, "touches.csv"))
    liked = touches["like"] - touches["unlike"]
    with Session(engine) as db:
        assert db.scalar(select(func.sum(Post.like_count))) == liked > 0
        assert db.scalar(select(func.count(Post.id))) == 25  # 글을 쓰지 않는다
        made = db.scalars(select(User).where(User.email.like("%@sim.tmi.invalid"))).all()
        assert {user.handle for user in made} == {"sim_0", "sim_1", "sim_2"}


def test_recommended_exposures_join_what_the_server_served(world, sent, monkeypatch):
    """추천 탭의 노출에만 번호가 있고, 그 번호로 서버의 기록에서 같은 글을 찾는다."""
    served: dict[str, set[int]] = {}
    checked = event_log.publish

    def publish(message, key=None):
        if message["event_type"] == "feed.served":
            payload = message["payload"]
            served.setdefault(payload["feed_request_id"], set()).update(payload["post_ids"])
        return checked(message, key)

    monkeypatch.setattr(event_log, "publish", publish)
    tabs = ("recommended", "latest", "following")
    result, _, _ = go(monkeypatch, world, [visit(n, n % 3, tab=tabs[n % 3]) for n in range(9)])

    assert result == "오늘 계획을 마침"
    seen = [m["payload"] for m in sent if m["event_type"] == "post.exposed"]
    shown = [p for p in seen if p["surface"] == "home_recommended"]
    assert shown and all(p["post_id"] in served[p["feed_request_id"]] for p in shown)
    others = [p for p in seen if p["surface"] != "home_recommended"]
    assert others and not any("feed_request_id" in p for p in others)


def test_reactions_and_detail_views_join_an_earlier_impression(world, sent, engine, monkeypatch):
    """상세 열람은 목록의 노출로, 좋아요와 저장은 같은 글의 노출로 이어진다."""
    result, _, _ = go(monkeypatch, world, [visit(n, n % 3, views=30) for n in range(12)])

    assert result == "오늘 계획을 마침"
    seen = {
        m["payload"]["impression_id"]: m["payload"]
        for m in sent
        if m["event_type"] == "post.exposed"
    }
    views = [m["payload"] for m in sent if m["event_type"] == "post.viewed"]
    came = [p for p in views if "from_impression_id" in p]
    assert came and all(
        seen[p["from_impression_id"]]["post_id"] == p["post_id"]
        and seen[p["from_impression_id"]]["surface"] != "post_detail"
        for p in came
    )
    with Session(engine) as db:
        added = select(EventOutbox).where(
            EventOutbox.event_type.in_(["like.added", "bookmark.added"])
        )
        reactions = [event.payload for event in db.scalars(added)]
    assert reactions and all(seen[p["impression_id"]]["post_id"] == p["post_id"] for p in reactions)


def test_joining_survives_lost_notes_and_taken_handles(world, engine, new_client, monkeypatch):
    signed_up(new_client(), "sim_1")  # 다른 사람이 먼저 쓰고 있는 핸들
    _, folder, _ = go(monkeypatch, world, [visit(n, n) for n in range(2)])
    (world[1] / "state/members.txt").unlink()  # 가입한 뒤 기록하기 전에 죽은 것과 같다
    go(monkeypatch, world, [visit(n + 5, n) for n in range(2)])
    names = Counter((row[1], row[2]) for row in live.rows(folder, "requests.csv"))
    assert names["signup", "201"] == 2 and names["login", "200"] == 2
    go(monkeypatch, world, [visit(n + 8, n) for n in range(2)])  # 이제는 바로 로그인한다
    with Session(engine) as db:
        made = db.scalars(select(User).where(User.email.like("%@sim.tmi.invalid"))).all()
        assert {user.handle for user in made} == {"sim_0", "sim_1_10"}
    assert not (folder / "errors.csv").exists()


def test_restart_does_not_repeat_visits(world, sent, monkeypatch):
    visits = [visit(n, n) for n in range(2)]
    _, folder, _ = go(monkeypatch, world, visits)
    before = len(sent)
    late = visit(5, 2, start=time.time() - 3600)
    go(monkeypatch, world, [late, *visits])
    assert len(sent) == before
    assert [r[4] for r in live.rows(folder, "visits.csv")].count("missed") == 1
    assert go(monkeypatch, world, visits)[0] == ""  # 다 마쳤으면 조용히 끝난다


def test_trial_reports_whether_kafka_received(world, monkeypatch):
    config, root = world
    people = [persona(n) for n in range(3)]
    monkeypatch.setattr(live.plan_day, "load", lambda _: people)
    counts = iter((167, 170))  # 좋아요만 발행기를 거쳐 도착한 경우
    monkeypatch.setattr(live, "activity_count", lambda _: next(counts))
    plan = live.test_visits
    monkeypatch.setattr(live, "test_visits", lambda n: [v | {"start": 0} for v in plan(n)])
    monkeypatch.setattr(live, "LATE", 10**10)
    monkeypatch.setattr(live, "time", FastTime())
    text = live.test(config, root, PASSWORD, 3)
    assert "오늘 계획을 마침" in text and "거절 0건" in text
    assert "백엔드에 Kafka 설정이 없는" in text
    assert not (root / "STOP").exists() and not (root / "heartbeat").exists()


def test_wrong_password_stops_quickly(world, monkeypatch):
    go(monkeypatch, world, [visit(n + 20, n, views=5) for n in range(3)])
    (folder,) = [p for p in (world[1] / "state").iterdir() if p.is_dir()]
    (folder / "requests.csv").unlink()
    result, folder, stopper = go(
        monkeypatch, world, [visit(n, n % 3) for n in range(9)], password="wrong-password"
    )
    assert result == "멈춤" and "거절됨" in stopper.file.read_text("utf-8")
    # 계정당 10분에 5번이면 잠긴다. 그 전에 멈춘다.
    assert len(live.rows(folder, "requests.csv")) <= 8


def test_server_errors_stop_everything(world, monkeypatch):
    def broken(*_):
        raise RuntimeError

    monkeypatch.setattr("tmi_sns.modules.feed.recommend.recommended", broken)
    monkeypatch.setattr(live, "ENOUGH", 5)
    result, folder, stopper = go(monkeypatch, world, [visit(n, n % 3) for n in range(9)])
    assert result == "멈춤" and "실패" in stopper.file.read_text("utf-8")


def test_resumes_only_after_service_recovers(world, monkeypatch):
    config, root = world
    monkeypatch.setattr(live, "day_plan", lambda *_: [visit(1)])
    live.Stopper(root).stop(f"{live.AUTO} 시험")
    assert "멈춰 있음" in live.watch(config, root)  # 아직 30분이 지나지 않음
    monkeypatch.setattr(live, "REST_MINUTES", 0)
    dead = config | {"port": 1}
    assert "멈춰 있음" in live.watch(dead, root)  # 서비스가 아직 답하지 않음
    assert "다시 시작" in live.watch(config, root) and not (root / "STOP").exists()
    for _ in range(live.AUTO_STOPS_A_DAY - 1):
        (root / "STOP").unlink(missing_ok=True)
        live.Stopper(root).stop(f"{live.AUTO} 시험")
    assert "멈춰 있음" in live.watch(config, root)  # 하루 한도
    (root / "STOP").unlink()
    (root / "stops.log").unlink()
    live.Stopper(root).stop("사람이 멈춤")
    assert "멈춰 있음" in live.watch(config, root)


def test_ends_at_the_set_time(world, monkeypatch):
    config, root = world
    # 느린 CI에서도 방문이 시작된 뒤, 끝나기 전에 멈추도록 넉넉히 둔다.
    until = datetime.fromtimestamp(time.time() + 10, UTC).isoformat()
    long = [visit(n, n, views=100_000, queries=[]) for n in range(2)]
    monkeypatch.setattr(scenario.Visitor, "wait", lambda self, ms: self.clock.sleep(4_000))
    result, folder, stopper = go(monkeypatch, (config | {"until": until}, root), long)
    assert "종료 시각" in result and not stopper.file.exists()
    assert {row[4] for row in live.rows(folder, "visits.csv")} == {"stopped"}
    assert live.watch(config | {"until": until}, root) == "정해 둔 기간이 끝남"


def test_stop_file_ends_running_visits(world, monkeypatch):
    config, root = world
    threading.Timer(6, lambda: live.Stopper(root).stop("시험")).start()
    long = [visit(n, n, views=100_000, queries=[]) for n in range(3)]
    monkeypatch.setattr(scenario.Visitor, "wait", lambda self, ms: self.clock.sleep(4_000))
    began = time.monotonic()
    result, folder, _ = go(monkeypatch, world, long)
    assert result == "멈춤" and time.monotonic() - began < 15
    assert {row[4] for row in live.rows(folder, "visits.csv")} == {"stopped"}


# ---- 서버 없이 ----


def test_events_are_sent_again_with_same_id():
    clock = scenario.VirtualClock(time.time())
    answers, bodies = [(503, None), (202, {"accepted": 1, "rejected": 0})], []

    class Flaky:
        def call(self, name, method, path, body=None):
            bodies.append(json.loads(json.dumps(body["events"])))
            return answers.pop(0)

    class Quiet:
        def __getattr__(self, _):
            return lambda *a: None

    visitor = scenario.Visitor(visit(1), Flaky(), clock, Quiet())
    visitor.emit("post.viewed", {"impression_id": scenario.new_id(random.Random(1)), "post_id": 1})
    visitor.wait(61_000)
    assert len(bodies) == 2 and bodies[0] == bodies[1] and not visitor.waiting


def test_slow_answers_stop(tmp_path):
    stopper = live.Stopper(tmp_path)
    guard = live.Guard(CONFIG | {"stop_p95_ms": 2000}, stopper)
    for _ in range(live.ENOUGH):
        guard.seen(200, 1999)
    assert not stopper.check()
    for _ in range(live.ENOUGH):
        guard.seen(200, 2500)
    assert stopper.check()


def test_dry_run_never_opens_a_socket(tmp_path, monkeypatch):
    def refuse(*_, **__):
        raise AssertionError("네트워크를 쓰면 안 됨")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(live.plan_day, "load", lambda _: [persona(n) for n in range(70)])
    config = CONFIG | {"days": {SATURDAY.isoformat(): 20}}
    text = live.report(live.dry_run(config, SATURDAY, tmp_path))
    assert "거절 0건" in text and "post.exposed" in text


def test_run_needs_send_and_encryption(tmp_path, monkeypatch):
    (tmp_path / "config.json").write_text(json.dumps(CONFIG), encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["live.py", "--root", str(tmp_path), "run"])
    with pytest.raises(SystemExit, match="--send"):
        live.main()
    outside = CONFIG | {"address": "192.0.2.1"}
    with pytest.raises(SystemExit, match="암호화"):
        live.connect(outside)


def test_watch_tells_dead_runner(tmp_path, monkeypatch):
    monkeypatch.setattr(live, "day_plan", lambda *_: [visit(1)])
    assert live.watch(CONFIG, tmp_path).startswith("경고")
    (tmp_path / "heartbeat").write_text(str(int(datetime.now(UTC).timestamp())))
    assert live.watch(CONFIG, tmp_path).startswith("정상")
    live.Stopper(tmp_path).stop("이유")
    assert "이유" in live.watch(CONFIG, tmp_path)


def test_night_people_come_after_midnight_and_do_not_overlap():
    visits = [
        {
            "id": f"1229-P{n:06d}-1",
            "account": n,
            "member": {},
            "join": n == 0,
            "start": 0.0,
            "views": 40,
            "queries": ["a", "b"],
            "social": {"post": True},
        }
        for n in range(20)
    ]
    day = date(2026, 12, 29)
    midnight = datetime(2026, 12, 29, tzinfo=live.plan_day.KST).timestamp()
    for visit in visits:
        visit["start"] = midnight + 10 * 3600
    live.add_night(visits, day, {"0": 6, "3": 2, "7": 5}, 1)
    night = [visit for visit in visits if "-n" in visit["id"]]
    assert len(night) == 13 and len({visit["id"] for visit in visits}) == len(visits)
    assert [int((visit["start"] - midnight) // 3600) for visit in night].count(0) == 6
    assert all(visit["account"] and visit["views"] == 20 for visit in night)
    assert not any(visit["social"]["post"] for visit in night)
    assert all(visit["social"]["post"] for visit in visits if "-n" not in visit["id"])
    for person in {visit["account"] for visit in night}:
        times = sorted(visit["start"] for visit in visits if visit["account"] == person)
        assert all(b - a > 1800 for a, b in zip(times, times[1:], strict=False))


def test_peak_keeps_everyone_online_together():
    day = date(2026, 12, 29)
    visits = [
        {
            "id": f"1229-P{n:06d}-1",
            "account": n,
            "member": {},
            "join": n == 0,
            "start": 9e9,
            "views": 40,
            "queries": [],
            "social": {"post": True},
        }
        for n in range(40)
    ]
    peaks = [
        {"at": "2026-12-28T23:30:00+09:00", "people": 5, "minutes": 20},
        {"at": "2026-12-29T01:00:00+09:00", "people": 30, "minutes": 21},
    ]
    live.add_peaks(visits, day, peaks, 1)
    peak = [visit for visit in visits if "-k" in visit["id"]]
    begin = datetime.fromisoformat(peaks[1]["at"]).timestamp()
    assert len(peak) == 90 and len({visit["account"] for visit in peak}) == 30
    assert all(begin <= visit["start"] < begin + 21 * 60 for visit in peak)
    assert not any(visit["social"]["post"] or visit["account"] == 0 for visit in peak)

    rows = [[v["id"], "DAILY", str(v["start"]), str(v["start"] + 420), "done"] for v in peak]
    asked = [[str(begin + 300 + n), "feed", "200", "50"] for n in range(120)]
    line = live.peak_summary(rows, [*asked, [str(begin + 500), "feed", "503", "900"]])[0]
    assert "피크 01:00~" in line and "실패 1/121" in line
    assert int(line.split("동시 최대 ")[1].split("명")[0]) >= 30


def test_companies_write_one_prepared_post_a_day(world, engine, monkeypatch):
    day, next_day = date(2026, 12, 28), date(2026, 12, 29)
    visits: list[dict] = []
    live.add_companies(visits, day, day, 1)
    assert len(visits) == 20 and len({visit["account"] for visit in visits}) == 5
    later: list[dict] = []
    live.add_companies(later, next_day, day, 1)
    said = [visit["say"]["title"] for visit in visits + later if "say" in visit]
    assert len(said) == len(set(said)) == 10

    now = time.time()
    writing = [visit | {"start": now, "views": 3} for visit in visits if "say" in visit]
    result, folder, _ = go(monkeypatch, world, writing)
    assert result == "오늘 계획을 마침" and not live.rows(folder, "errors.csv")
    with Session(engine) as db:
        assert db.scalar(select(func.count()).select_from(User)) == 6
        titles = set(db.scalars(select(Post.title)))
    assert {visit["say"]["title"] for visit in writing} <= titles
