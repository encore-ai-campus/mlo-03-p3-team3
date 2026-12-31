"""사람마다 다른 하루(life)를 켠 회원의 계획과, 쉬는 동안 화면처럼 움직이는지."""

import json
from collections import Counter, defaultdict
from datetime import UTC, date, datetime

import pytest

from tests.events.test_live_simulator import CONFIG, go, live, scenario, visit, world  # noqa: F401

HOLIDAY, MONDAY = date(2027, 1, 1), date(2027, 1, 4)
PLAN = CONFIG | {
    "days": {"2026-12-31": 900, "2027-01-01": 900, "2027-01-04": 900},
    "holidays": ["2027-01-01"],
    "stay": 0.8,
    "social": 1,
    "seed": 257,
    "night": {"0": 40, "23": 60},
    "until": "2027-01-05T01:00:00+09:00",
}
LIFE = {"people": [[700, 899]]}


@pytest.fixture(scope="module")
def monday():
    return live.day_plan(PLAN | {"life": LIFE}, MONDAY)


def mine(visits):
    return [v for v in visits if v.get("life")]


def minutes(v):
    return sum(map(sum, v["life"]["stints"])) / 60


def test_only_the_chosen_people_change(monday):
    before = live.day_plan(PLAN, MONDAY)
    others = lambda visits: [v for v in visits if v["account"] < 700]  # noqa: E731
    assert others(monday) == others(before)
    assert {v["account"] for v in mine(monday)} <= set(range(700, 900))
    assert monday == live.day_plan(PLAN | {"life": LIFE}, MONDAY)


def test_some_people_stay_for_hours_and_others_drop_by(monday):
    use = defaultdict(float)
    style = {}
    for v in mine(monday):
        use[v["account"]] += minutes(v)
        style[v["account"]] = v["life"]["style"]
    assert set(style.values()) == set(live.life.STYLES)
    assert sum(total >= 180 for total in use.values()) >= 10
    assert max(use[n] for n, name in style.items() if name == "rare") <= 40
    long = [v for v in mine(monday) if v["life"]["style"] == "long" and minutes(v) > 60]
    # 오래 머물러도 쉬지 않고 보지는 않는다.
    assert long and all(
        5 * 60 <= look <= 20 * 60 for v in long for look, _ in v["life"]["stints"][:-1]
    )
    assert all(rest <= 25 * 60 for v in mine(monday) for _, rest in v["life"]["stints"])


@pytest.mark.parametrize("day", [HOLIDAY, MONDAY])
def test_visits_of_one_person_do_not_meet_and_end_by_midnight(day):
    by_person = defaultdict(list)
    for v in mine(live.day_plan(PLAN | {"life": LIFE}, day)):
        by_person[v["account"]].append((v["start"], v["start"] + minutes(v) * 60))
    midnight = datetime(day.year, day.month, day.day, tzinfo=live.plan_day.KST).timestamp()
    for spans in by_person.values():
        assert all(b[0] - a[1] >= 29 * 60 for a, b in zip(spans, spans[1:], strict=False))
        assert spans[0][0] >= midnight and spans[-1][1] <= midnight + 24 * 3600


def test_weekend_writers_do_not_write_on_a_monday(monday):
    people = live.plan_day.load("personas_v2.csv")
    writers = {people[v["account"]]["게시_요일_cron"] for v in mine(monday) if v["social"]["post"]}
    assert writers and "0,6" not in writers


def test_each_person_has_a_few_friends_and_interests(monday):
    for v in mine(monday):
        pull = Counter("love" if by > 1 else "hate" for by in v["life"]["pull"].values())
        assert (
            5 <= len(v["life"]["friends"]) <= 15
            and v["member"]["handle"] not in v["life"]["friends"]
        )
        assert 2 <= pull["love"] <= 3 and 1 <= pull["hate"] <= 2


def test_people_who_join_that_day_always_come():
    visits = live.day_plan(PLAN | {"life": LIFE, "days": {"2027-01-04": 900}}, MONDAY)
    joins = Counter(v["account"] for v in visits if v["join"])
    assert set(joins) == set(range(900)) and set(joins.values()) == {1}


def test_wrong_ranges_are_refused():
    groups = {"from": "2027-01-01", "first": 600, "sizes": {"regular": 20}}
    with pytest.raises(SystemExit):
        live.day_plan(PLAN | {"life": {"people": [[800, 999]]}}, MONDAY)
    with pytest.raises(SystemExit):
        live.day_plan(PLAN | {"life": {"people": [[0, 599], [610, 629]]}, "groups": groups}, MONDAY)
    live.day_plan(PLAN | {"life": {"people": [[0, 599], [620, 639]]}, "groups": groups}, MONDAY)


# ---- 화면처럼 쉬기 ----


def living(stints, **changes):
    life = {
        "style": "long", "stints": stints, "speed": 1, "like": 1, "detail": 1,
        "pull": {"CAFE": 2, "PHOTO": 1.6, "SPORTS": 0.3}, "friends": [], "since": 0, "check": False,
    }  # fmt: skip
    return visit(1, **{"queries": [], "views": 400, "badges": True, "life": life} | changes)


class Screen:
    """부른 것과 때를 적는 가짜 서비스."""

    def __init__(self, clock, tmp_path):
        self.clock, self.asked, self.person = clock, [], None
        self.fake = live.FakeClient(
            clock, live.Log(tmp_path), scenario.random.Random(1), {"join": False, "member": {}}
        )

    def call(self, name, *args):
        hidden = bool(self.person and self.person.hidden)
        self.asked.append((self.clock.now(), name, args[1], hidden))
        return self.fake.call(name, *args)


def browse(v, tmp_path, screen=Screen):
    clock = scenario.VirtualClock(1_800_000_000)
    client = screen(clock, tmp_path)
    person = client.person = scenario.Visitor(v, client, clock, live.Log(tmp_path))
    rests, rest = [], person.rest

    def spy(until):
        begin = clock.now()
        rest(until)
        rests.append((begin, clock.now()))

    person.rest = spy
    began = clock.now()
    person.run()
    return client, rests, (clock.now() - began).total_seconds()


@pytest.mark.parametrize("device", ["desktop", "mobile"])
def test_a_hidden_screen_only_checks_for_news(tmp_path, device):
    v = living([[300, 900], [300, 600], [300, 0]], device=device)
    client, rests, took = browse(v, tmp_path)
    assert len(rests) == 2 and 2300 < took < 2900
    during = {name for _, name, _, hidden in client.asked if hidden}
    assert during == ({"badge_rooms", "badge_alerts"} if device == "desktop" else set())
    begin, end = rests[0]
    checks = [at for at, name, *_ in client.asked if name == "badge_rooms" and begin < at <= end]
    if device == "desktop":  # 5분까지는 30초마다, 그 뒤에는 1분마다
        gaps = [(b - a).total_seconds() for a, b in zip(checks, checks[1:], strict=False)]
        assert max(gaps[:8]) < 32 and min(gaps[-4:]) > 59
    else:  # 돌아왔을 때 한 번 확인한다
        assert len(checks) == 1 and (end - checks[0]).total_seconds() < 1


def test_the_longer_they_stay_the_less_they_react(tmp_path):
    v = living([[60, 0]])
    clock = scenario.VirtualClock(1_800_000_000)
    person = scenario.Visitor(v, Screen(clock, tmp_path), clock, live.Log(tmp_path))
    cafe = {"title": "라떼 카페", "tags": []}
    ball = {"title": "축구 경기 응원", "tags": []}
    plain = {"title": "아무 이야기", "tags": []}
    assert person.interest(cafe) > person.interest(plain) > person.interest(ball)
    before = person.interest(cafe)
    person.worn = 90
    assert person.interest(cafe) < before * 0.6


def test_new_alerts_open_the_post_and_old_ones_do_not(tmp_path):
    class Alerts(Screen):
        def call(self, name, *args):
            got = super().call(name, *args)
            if name != "alerts":
                return got
            row = {"target_type": "post", "target_id": 77, "read": False}
            return 200, {
                "items": [row | {"created_at": datetime.fromtimestamp(at, UTC).isoformat()}]
            }

    at = 1_799_999_000
    for since, opened in ((at - 1, True), (at + 1, False)):
        v = living([[60, 0]])
        v["life"] |= {"since": since, "check": True}
        client, *_ = browse(v, tmp_path, Alerts)
        first = client.asked[: [name for _, name, *_ in client.asked].index("feed")]
        assert (("post", "/api/posts/77") in [(name, path) for _, name, path, _ in first]) is opened


# ---- 팔로잉 탭 ----


@pytest.mark.parametrize("life", [False, True])
def test_a_short_following_feed_goes_on_with_recommended(tmp_path, life):
    class Few(Screen):
        def call(self, name, *args):
            got = super().call(name, *args)
            if name == "feed" and "tab=following" in args[1]:
                return 200, {"items": got[1]["items"][:1], "next_cursor": None}
            return got

    v = living([[200, 0]]) if life else visit(1, queries=[], views=12)
    client, _, took = browse(v | {"tab": "following"}, tmp_path, Few)
    tabs = [
        path.split("tab=")[1].split("&")[0] for _, name, path, _ in client.asked if name == "feed"
    ]
    assert tabs[:2] == ["following", "recommended"] and tabs.count("following") == 1
    assert took > 20
    lines = (tmp_path / "events.jsonl").read_text(encoding="utf-8").splitlines()
    seen = [
        event["payload"]
        for event in map(json.loads, lines)
        if event["event_type"] == "post.exposed"
    ]
    seen = [(each["surface"], each["position"]) for each in seen if each["position"]]
    # 보다가 다른 탭에 다녀오면 같은 글의 노출이 둘이다.
    assert {where for where, position in seen if position == 1} == {"home_following"}
    assert {where for where, position in seen if position > 1} == {"home_recommended"}
    assert life or max(position for _, position in seen) == 12


# ---- 진짜 서버 ----


def test_server_accepts_a_long_visit(world, monkeypatch):  # noqa: F811
    social = {"comments": 3, "post": True, "answer": 1, "topic": "카페", "casual": False}
    visits = [
        living([[1, 0], [1, 0]], social=dict(social), id=f"T-{n}", account=n,
               member=visit(n, n)["member"], device=device, views=40)
        for n, device in enumerate(("desktop", "mobile"))
    ]  # fmt: skip
    _, folder, _ = go(monkeypatch, world, visits)
    assert not live.rows(folder, "errors.csv")
    assert {row[4] for row in live.rows(folder, "visits.csv")} == {"done"}
    assert {row[3] for row in live.rows(folder, "batches.csv")} == {"0"}
    assert {row[2] for row in live.rows(folder, "requests.csv")} <= {"200", "201", "202", "204"}
    names = Counter(row[1] for row in live.rows(folder, "requests.csv"))
    assert names["alerts"] == 2 and names["badge_rooms"] > 2
    assert len(live.rows(folder, "life.csv")) == 2 and "몇 시간 머묾" in live.report(folder)


# ---- 매일 오는 회원과 읽은 만큼의 댓글 ----


def test_steady_people_come_almost_every_day_and_others_stay_the_same():
    often = {"people": [[0, 99]], "stay": 0.8, "rare": 0.05}
    plain, more = PLAN | {"life": {"people": [[0, 199]]}}, None
    more = plain | {"life": plain["life"] | {"steady": often}}
    day = date(2027, 1, 4)
    config = {"days": {"2027-01-04": 200, "2027-01-03": 200}, "night": {}, "groups": None}
    before, after = (live.day_plan(c | config, day) for c in (plain, more))
    came = [{v["account"] for v in each if v["account"] < 100} for each in (before, after)]
    assert len(came[1]) > len(came[0]) and len(came[1]) >= 88

    def rest(each):
        return [(v["id"], v["life"]["stints"]) for v in each if 100 <= v["account"] < 200]

    assert rest(before) == rest(after)


def test_comments_and_searches_grow_with_reading():
    config = PLAN | {"days": {"2027-01-04": 300, "2027-01-03": 300}, "night": {}, "groups": None}
    config |= {"life": {"people": [[0, 299]]}, "social": 1}
    visits = live.day_plan(config, date(2027, 1, 4))
    long = [v for v in visits if v["views"] > 300]
    short = [v for v in visits if v["views"] < 40]

    def per_view(each, value):
        return sum(value(v) for v in each) / sum(v["views"] for v in each)

    for value in (lambda v: v["social"]["comments"], lambda v: len(v["queries"])):
        assert 0.4 < per_view(long, value) / per_view(short, value) < 2.5
    assert max(v["social"]["most"] for v in long) > 8 == min(v["social"]["most"] for v in short)
