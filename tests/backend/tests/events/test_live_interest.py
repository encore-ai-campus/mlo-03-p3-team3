"""관심사에 따른 반응과, 하루 계획을 몇 시간에 줄여 넣는 설정."""

import json
import random
from collections import Counter
from datetime import date, datetime, timedelta
from unittest.mock import Mock

import pytest

from tests.events.test_live_simulator import CONFIG, go, live, scenario, visit, world  # noqa: F401

DAY = date(2026, 12, 31)
PHRASES = live.PHRASES


def posts() -> list[dict]:
    """준비한 글을 피드에서 보이는 모양으로."""
    out = []
    for name in ("posts", "season", "trend", "stories"):
        for line in (PHRASES / f"{name}.jsonl").read_text(encoding="utf-8").splitlines():
            row = json.loads(line)
            if row.get("title"):
                out.append(
                    {
                        "id": len(out) + 1,
                        "title": row["title"],
                        "excerpt": row["content"][:120],
                        "tags": row.get("tags", []),
                        "created_at": "2026-12-31T00:00:00Z",
                        "media": [],
                    }
                )
    return out


ALL = posts()


class Feed:
    """글을 차례로 주고 모두 받아 주는 서버."""

    def __init__(self, seed: int) -> None:
        self.rng, self.calls, self.posts = random.Random(seed), [], {}

    def call(self, name, method, path, body=None):
        self.calls.append((name, method, path, json.dumps(body, sort_keys=True)))
        if name == "feed":
            page = self.rng.sample(ALL, 20)
            self.posts |= {post["id"]: post for post in page}
            return 200, {"items": page, "next_cursor": "더", "feed_request_id": "f"}
        if name == "post":
            post = self.posts[int(path.rsplit("/", 1)[1])]
            return 200, post | {"content": post["excerpt"]}
        if method in ("PUT", "DELETE"):
            return 204, None
        if method == "POST":
            return 201, {"id": 1}
        return 200, {"items": []}


def browse(number: int, **changes):
    feed, log = Feed(number), Mock()
    clock = scenario.VirtualClock(datetime(2026, 12, 31, 3, tzinfo=live.plan_day.KST).timestamp())
    data = visit(number, queries=[], views=60) | changes
    user = scenario.Visitor(data, feed, clock, log)
    user.run()
    return user, feed, log


SOCIAL = {"comments": 1.5, "post": False, "answer": 0, "topic": "카페", "casual": True}


@pytest.fixture
def quiet(monkeypatch):
    """댓글에 답하거나 팔로우하는 일은 이 시험과 관계없다. 앞 시험이 쓴 문장 기록도 비운다."""
    monkeypatch.setattr(scenario.words, "BOOK", scenario.words.Book())
    monkeypatch.setattr(scenario.Visitor, "answer_comments", lambda *_: None)
    monkeypatch.setattr(scenario.Visitor, "follow", lambda *_: None)


def test_it_uses_no_extra_random_numbers(monkeypatch, quiet):
    # 배수가 1이면 켜도 끈 것과 보낸 요청, 다음 난수까지 같다. 반응 말고는 바꾸는 것이 없다.
    monkeypatch.setattr(scenario, "INTEREST_PULL", 1)
    for number in range(12):
        off, plain, log = browse(number, social=SOCIAL)
        on, same, _ = browse(number, social=SOCIAL, taste=True)
        assert plain.calls == same.calls
        assert off.rng.random() == on.rng.random()
        assert "tastes.csv" not in str(log.row.call_args_list)


def test_interest_changes_who_reacts_not_how_much(quiet):
    seen: dict[bool, Counter] = {}
    totals: dict[bool, Counter] = {}
    clusters = list(scenario.INTERESTS)
    for on in (False, True):
        seen[on], totals[on] = Counter(), Counter()
        for number in range(360):
            cluster = clusters[number // 6 % len(clusters)]
            changes = {"interest": cluster, "social": SOCIAL | {"comments": 4}, "taste": on}
            user, feed, _ = browse(number, **changes)
            totals[on].update(call[0] for call in feed.calls)
            seen[on].update(user.tasted)
    for name in ("like", "bookmark", "comment"):
        assert totals[True][name] == pytest.approx(totals[False][name], rel=0.15), name
    rate = {mine: seen[True]["like", mine] / seen[True]["seen", mine] for mine in (True, False)}
    assert 1.7 < rate[True] / rate[False] < 2.6


def test_words_are_separate_from_searches_and_ads():
    texts = [" ".join([post["title"], post["excerpt"], *post["tags"]]) for post in ALL]
    assert scenario.INTERESTS.keys() == live.plan_day.SEARCH_TERMS.keys()
    for cluster, taste in scenario.INTERESTS.items():
        assert all(len(word) > 1 for word in taste["words"]), cluster  # '새'는 '새로'에도 걸린다
        share = sum(any(word in text for word in taste["words"]) for text in texts) / len(texts)
        # 문장을 많이 더했으면 share를 다시 적는다. 어긋나면 전체 반응 수가 달라진다.
        assert taste["share"] == pytest.approx(share, abs=0.01), cluster
    ad = {
        "creative": {
            "id": 1, "headline": "원두", "body": "커피", "landing": {"type": "url", "url": "x"},
        },
        "impression_token": "t",
    }  # fmt: skip
    trait = {key: "0.3" for key in scenario.AD_KEYS}
    calls = []
    for on in (False, True):
        log = Mock()
        user = scenario.Visitor(
            visit(3) | {"ads": trait, "taste": on}, Feed(1), scenario.VirtualClock(0), log
        )
        for place in range(20):
            user.look_ad(ad, place)
        calls.append(str(log.row.call_args_list))
    assert calls[0] == calls[1]


@pytest.fixture
def config():
    return CONFIG | {
        "days": {"2026-12-30": 120, "2026-12-31": 120}, "stay": 1, "social": 1, "seed": 257,
        "night": {"0": 5, "6": 5}, "badges": True,
    }  # fmt: skip


def test_plan_is_the_same_until_turned_on(config):
    plain = live.day_plan(config, DAY)
    assert plain == live.day_plan(config | {"interest": False, "squeeze": {}}, DAY)
    assert not [v for v in plain if "taste" in v]
    on = live.day_plan(config | {"interest": True}, DAY)
    assert [v | {"taste": True} for v in plain] == on


def test_a_day_fits_in_a_few_hours(config):
    plain = live.day_plan(config, DAY)
    small = live.day_plan(config | {"squeeze": {"2026-12-31": [2, 7.75]}}, DAY)
    starts = [datetime.fromtimestamp(v["start"], live.plan_day.KST) for v in small]
    assert starts == sorted(starts)
    assert starts[0].strftime("%H:%M") == "02:00" and starts[-1].strftime("%H:%M") == "07:45"
    assert [v | {"start": 0} for v in small] == [v | {"start": 0} for v in plain]
    # 다른 날은 그대로다.
    assert live.day_plan(config | {"squeeze": {"2026-12-30": [2, 8]}}, DAY) == plain


def test_report_shows_both_rates(world, monkeypatch):  # noqa: F811
    habits = {k: h._replace(skip=0, detail=1, like=1) for k, h in scenario.HABITS.items()}
    monkeypatch.setattr(scenario, "HABITS", habits)
    monkeypatch.setattr(scenario, "UNDO_TOUCH", 0)
    visits = [
        visit(n, n, queries=[], views=5, taste=True, interest=c)
        for n, c in enumerate(("CAFE", "GAME"))
    ]
    _, folder, _ = go(monkeypatch, world, visits)
    assert not live.rows(folder, "errors.csv")
    rows = {row[0]: [int(n) for n in row[1:]] for row in live.rows(folder, "tastes.csv")}
    # 글이 모두 라떼 이야기라 CAFE에게만 관심사 글이다.
    assert rows["T-0"][:4] == [5, 0, 5, 0] and rows["T-1"][:2] == [0, 5]
    likes = sum(row[1] == "like" for row in live.rows(folder, "touches.csv"))
    assert likes == sum(row[2] + row[3] for row in rows.values())
    assert "관심사 글 50.0%" in live.report(folder)


# ---- 소재마다 다른 광고 반응 ----


def show_ads(effects, times=400, creative=1, again=0):
    """한 회원이 그날 again번 본 소재를 한 번 더 보는 일을 여러 번 해 본다."""
    ad = {
        "creative": {
            "id": creative, "headline": "원두", "body": "커피",
            "landing": {"type": "url", "url": "x", "handle": "shop", "post_id": None},
        },
        "impression_token": "t", "post": {"id": 9},
    }  # fmt: skip
    trait = {key: "0" for key in scenario.AD_KEYS} | {"무관심_클릭": "0.3", "머무는_배수": "1"}
    did, won = Counter(), Counter()
    for number in range(times):
        log = Mock()
        seen = {"ads_today": Counter({creative: again}), "ad_effects": effects, "social": SOCIAL}
        one = visit(number) | {"ads": trait} | seen
        user = scenario.Visitor(one, Feed(number), scenario.VirtualClock(0), log)
        user.touch = lambda what, *_a, **_k: won.update([what])
        user.follow_to = lambda *_a: won.update(["follow"])
        user.look_ad(ad, 1)
        did.update(log.row.call_args_list[-1].args[-1].split("+"))
        assert user.ads_today[creative] == again + 1
    return did, won


def test_only_some_creatives_wear_out():
    tired = {"tired": {"share": 0.3, "fast": 0.25, "slow": 0.03}}
    fast = [n for n in range(1, 200) if scenario.wear(tired, n) == 0.25]
    assert 40 < len(fast) < 80 and scenario.wear({}, fast[0]) == 0
    slow = next(n for n in range(1, 200) if n not in fast)

    def drop(creative):
        first, later = (show_ads(tired, 600, creative, n)[0]["viewed"] for n in (0, 4))
        return 1 - later / first

    assert drop(fast[0]) > 0.45 and drop(slow) < 0.25
    assert show_ads({}, 300, again=0)[0] == show_ads({}, 300, again=9)[0]


def test_appeal_changes_only_the_named_creative():
    hit, fan = {"click": 1.4, "follow": 0.3, "like": 0.3}, {"click": 0.6, "follow": 5, "like": 4}
    effects = {"appeal": {"1": hit, "2": fan}}
    (plain, plain_won), (many, few_won), (few, many_won) = (
        show_ads(*args) for args in (({}, 1500), (effects, 1500, 1), (effects, 1500, 2))
    )
    assert many["clicked"] > plain["clicked"] * 1.2 > few["clicked"] * 1.5
    assert (many["clicked"] + few["clicked"]) / 2 == pytest.approx(plain["clicked"], rel=0.15)
    for what in ("follow", "like"):
        assert many_won[what] / few["clicked"] > 4 * few_won[what] / many["clicked"]
    assert plain_won["like"] == 0  # 매력을 정하지 않은 링크 광고는 전과 같다
    assert show_ads(effects, 300, 3)[0] == show_ads({}, 300, 3)[0]


# ---- 새 피드 카드 ----


def test_new_card_reads_in_the_feed(monkeypatch, quiet):
    monkeypatch.setattr(scenario, "CUT", 40)  # 시험용 글은 짧다
    went, wrote, saved, unfolded = Counter(), Counter(), Counter(), 0
    for number in range(240):
        for card in (False, True):
            _, feed, log = browse(number, social=SOCIAL, card=card)
            names = Counter(call[0] for call in feed.calls)
            went[card] += names["post"]
            wrote[card] += names["comment"]
            saved[card] += names["bookmark"]
            assert card or not names["unfold"]
            unfolded += names["unfold"]
            for name, method, path, _ in feed.calls:
                if name == "unfold":
                    assert method == "GET"
                    assert len(feed.posts[int(path.rsplit("/", 1)[1])]["excerpt"]) > 40
    assert unfolded > 100
    assert went[True] < went[False] * 0.8
    for count in (wrote, saved):
        assert count[True] == pytest.approx(count[False], rel=0.2)


def test_unfolding_leaves_no_event(monkeypatch, quiet):
    monkeypatch.setattr(scenario, "CUT", 40)
    monkeypatch.setattr(scenario, "CARD_OPEN", 0)
    user, feed, _ = browse(3, card=True)  # 댓글을 쓰지 않으니 상세로 갈 일이 없다
    names = Counter(call[0] for call in feed.calls)
    sent = " ".join(call[3] for call in feed.calls if call[0] == "events")
    assert names["unfold"] and not names["post"] and not names["comments"]
    assert "post.exposed" in sent and "post.viewed" not in sent


def test_new_card_starts_on_its_day(config):
    plain = live.day_plan(config, DAY)
    assert live.day_plan(config | {"new_card": (DAY + timedelta(1)).isoformat()}, DAY) == plain
    on = live.day_plan(config | {"new_card": DAY.isoformat()}, DAY)
    assert all(visit.pop("card") for visit in on) and on == plain


# ---- 관심사 글을 더 오래 보기 ----

LIVES = {
    "style": "evening", "stints": [[900, 0]], "speed": 1, "like": 1, "detail": 1, "bio": "",
    "pull": {"CAFE": 2, "TRAVEL": 1.6, "SPORTS": 0.3}, "friends": [], "since": 0, "check": False,
}  # fmt: skip


def looks(feed: Feed, clusters: list[str]) -> dict[bool, list[int]]:
    """피드에서 관심사 글과 그 밖의 글을 본 시간."""
    words = [word for name in clusters for word in scenario.INTERESTS[name]["words"]]
    out: dict[bool, list[int]] = {True: [], False: []}
    for name, _, _, body in feed.calls:
        for event in json.loads(body)["events"] if name == "events" else ():
            seen = event["payload"]
            if event["event_type"] == "post.exposed" and seen["surface"] != "post_detail":
                post = feed.posts[seen["post_id"]]
                text = " ".join([post["title"], post["excerpt"], *post["tags"]])
                out[any(word in text for word in words)].append(seen["visible_ms"])
    return out


@pytest.mark.parametrize(
    "kind, clusters",
    [({"taste": True, "interest": "TRAVEL"}, ["TRAVEL"]), ({"life": LIVES}, ["CAFE", "TRAVEL"])],
)
def test_interest_look_holds_interest_posts_longer(quiet, kind, clusters):
    long, total = {}, {}
    for on in (False, True):
        seen = {True: [], False: []}
        for number in range(240):
            changes = kind | {"social": SOCIAL, "look": on}
            for mine, spent in looks(browse(number, **changes)[1], clusters).items():
                seen[mine] += spent
        long[on] = {mine: sum(ms >= 5000 for ms in ms_) / len(ms_) for mine, ms_ in seen.items()}
        total[on] = sum(map(sum, seen.values())) / sum(map(len, seen.values()))
    assert long[True][True] > long[False][True] * 1.15  # 검색어로는 관심사 글을 대부분 놓친다
    assert long[True][False] == pytest.approx(long[False][False], rel=0.05)
    # 관심사 글이 피드의 6~14%라 전체 평균은 조금만 는다. 1.4배로 보고 덜 건너뛰어 많아야 10%쯤이다.
    assert total[False] < total[True] < total[False] * 1.12


def test_interest_look_leaves_others_and_ads_alone(quiet):
    for number in range(12):  # 관심사 반응이 꺼진 회원은 보낸 요청과 다음 난수까지 같다
        off, plain, _ = browse(number, social=SOCIAL)
        on, same, _ = browse(number, social=SOCIAL, look=True)
        assert plain.calls == same.calls and off.rng.random() == on.rng.random()
    creative = {
        "headline": "원두", "body": "커피",
        "landing": {"type": "post", "post_id": 1, "handle": "shop"},
    }  # fmt: skip
    trait = {key: "0.3" for key in scenario.AD_KEYS} | {"머무는_배수": "1"}
    calls = []
    for look in (False, True):  # 광고 카드와, 눌러서 연 글을 보는 시간
        feed = Feed(1)
        feed.posts[1] = ALL[0]
        one = visit(3) | {"ads": trait, "taste": True, "look": look}
        user = scenario.Visitor(one, feed, scenario.VirtualClock(0), Mock())
        for place in range(40):
            user.look_ad({"creative": creative | {"id": place}, "impression_token": "t"}, place)
        user.finish()
        calls.append(feed.calls)
    assert calls[0] == calls[1] and any(call[0] == "post" for call in calls[0])


def test_interest_look_starts_on_its_day(config):
    plain = live.day_plan(config, DAY)
    later = config | {"interest_look": (DAY + timedelta(1)).isoformat()}
    assert live.day_plan(later, DAY) == plain
    on = live.day_plan(config | {"interest_look": DAY.isoformat()}, DAY)
    assert all(visit.pop("look") for visit in on) and on == plain
