"""가상 사용자의 광고 보기와 홍보, 트렌드 반영(simulation/live)을 실제 앱에 붙여 확인한다."""

import importlib
import json
import random
from collections import Counter
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from tests.ads.test_serving import ads_on, brand, make_ad  # noqa: F401
from tests.events.test_live_simulator import (  # noqa: F401
    CONFIG,
    SATURDAY,
    go,
    live,
    persona,
    scenario,
    sent,
    visit,
    world,
)
from tmi_sns.modules.accounts.models import User
from tmi_sns.modules.ads.models import (
    AdAccount,
    AdCampaign,
    AdClick,
    AdDailyDelivery,
    AdHiddenCreative,
    Advertiser,
)
from tmi_sns.modules.posts.models import Bookmark, Comment, Post

# 위의 test_live_simulator가 simulation/live를 경로에 넣는다.
words = importlib.import_module("words")
trends = importlib.import_module("trends")

EAGER = dict.fromkeys(scenario.AD_KEYS, "0") | {"머무는_배수": "50"}
CPC = {"bid_type": "cpc", "bid_amount": 100, "cap": 99}


def acts(folder) -> Counter:
    return Counter(act for row in live.rows(folder, "ads.csv") for act in row[5].split("+"))


def kinds(sent) -> Counter:  # noqa: F811
    return Counter(m["event_type"] for m in sent if m["event_type"].startswith("ad."))


@pytest.fixture(autouse=True)
def no_slips(monkeypatch):
    monkeypatch.setattr(scenario, "AD_SLIP", 0)


def test_ads_are_not_requested_unless_turned_on(world, engine, make_ad, sent, monkeypatch):  # noqa: F811
    make_ad(**CPC)
    _, folder, _ = go(monkeypatch, world, [visit(n, n % 3) for n in range(4)])
    with Session(engine) as db:
        assert db.scalar(select(func.count()).select_from(AdDailyDelivery)) == 0
    assert not kinds(sent) and not (folder / "ads.csv").exists()


def test_clicks_match_what_the_advertiser_is_charged(world, engine, make_ad, sent, monkeypatch):  # noqa: F811
    make_ad(**CPC)
    ads = EAGER | {"관심_클릭": "1", "무관심_클릭": "1"}
    _, folder, _ = go(monkeypatch, world, [visit(n, n, ads=ads, queries=[]) for n in range(5)])
    assert not (folder / "errors.csv").exists(), (folder / "errors.csv").read_text("utf-8")
    assert {row[3] for row in live.rows(folder, "batches.csv")} == {"0"}
    did, got = acts(folder), kinds(sent)
    with Session(engine) as db:
        charged = db.scalar(select(func.count()).select_from(AdClick))
        spend = db.scalar(select(func.sum(AdDailyDelivery.spend)))
    assert did["clicked"] == got["ad.clicked"] == charged > 0 and spend == 100 * charged
    assert did["viewed"] == got["ad.viewed"] and got["ad.exposed"] == len(
        live.rows(folder, "ads.csv")
    )
    assert "광고" in live.report(folder)


def test_hidden_ads_do_not_come_back(world, engine, make_ad, sent, monkeypatch):  # noqa: F811
    make_ad(cap=99)
    monkeypatch.setattr(scenario, "AD_SKIP", 0)
    monkeypatch.setattr(scenario, "AD_HIDE_CAP", 1)
    ads = EAGER | {"숨기기": "1"}
    # 첫 노출에서 반드시 숨기고, 이후 방문에서 같은 광고가 다시 나오지 않는지 본다.
    _, folder, _ = go(
        monkeypatch, world, [visit(n, 0, ads=ads, queries=[], views=8) for n in range(8)]
    )
    rows = [row[5] for row in live.rows(folder, "ads.csv")]
    assert len(rows) == 1 and "hidden" in rows[0]
    with Session(engine) as db:
        assert db.scalar(select(func.count()).select_from(AdHiddenCreative)) == 1
    left = [m for m in sent if m["event_type"] == "ad.exposed"][-1]
    assert left["payload"]["exit_reason"] == "removed"


def test_reactions_go_to_the_ad_post(world, engine, make_ad, monkeypatch):  # noqa: F811
    make_ad(cap=99)
    monkeypatch.setattr(scenario, "UNDO_TOUCH", 1)
    monkeypatch.setattr(scenario, "AD_SKIP", 0)
    book = words.Book()
    book.pools["ad_comment", None, True] = [
        {"id": "x", "content": "주문은 어떻게 해?", "hours": set(range(24))}
    ]
    monkeypatch.setattr(words, "Book", lambda *_: book)
    social = {"comments": 0, "post": False, "answer": 0, "topic": "라떼", "casual": True}
    ads = EAGER | {"좋아요": "1", "댓글": "1", "저장": "1"}
    go(monkeypatch, world, [visit(n, n, ads=ads, social=social, queries=[]) for n in range(2)])
    with Session(engine) as db:
        post = db.scalar(select(Post).where(Post.status == "ad"))
        assert len(db.scalars(select(Bookmark).where(Bookmark.post_id == post.id)).all()) == 2
        assert post.like_count == 2 and post.comment_count >= 2
        said = set(db.scalars(select(Comment.content).where(Comment.post_id == post.id)))
    assert said == {"주문은 어떻게 해?"}


def test_only_registered_advertisers_promote_and_only_once(world, engine, monkeypatch):  # noqa: F811
    copy = {
        "id": "ad-1",
        "title": "작업실 이야기",
        "content": "천천히 뜨고 있어요.",
        "headline": "손으로 뜬 목도리",
        "body": "겨울에 두를 목도리를 뜹니다.",
        "tags": ["뜨개질"],
        "hours": set(range(24)),
    }
    book = words.Book()
    book.pools["ad", "손뜨개 소품", False] = [copy]
    monkeypatch.setattr(words, "Book", lambda *_: book)
    social = {"comments": 0, "post": False, "answer": 0, "topic": "라떼", "casual": False}
    shop = lambda n: visit(n, 0, trade="손뜨개 소품", social=social, queries=[], views=5)  # noqa: E731
    go(monkeypatch, world, [shop(1)])
    with Session(engine) as db:
        me = db.scalar(select(User.id).where(User.handle == "sim_0"))
        assert db.scalar(select(func.count(Post.id)).where(Post.author_id == me)) == 0
        row = Advertiser(name="가상 가게", profile_user_id=me, created_by=me, status="active")
        db.add(row)
        db.flush()
        db.add(AdAccount(advertiser_id=row.id, balance=10_000))
        db.commit()
    go(monkeypatch, world, [shop(2)])
    _, folder, _ = go(monkeypatch, world, [shop(3)])
    assert not (folder / "errors.csv").exists(), (folder / "errors.csv").read_text("utf-8")
    with Session(engine) as db:
        [campaign] = db.scalars(select(AdCampaign)).all()
        # 심사와 시작은 사람이 한다.
        assert (campaign.status, campaign.review_status) == ("draft", "pending")
        assert db.scalar(select(func.count(Post.id)).where(Post.author_id == me)) == 1


# ---- 서버 없이 ----


def hot(name="핸드드립", interest="CAFE", words_=("핸드드립", "원두 추천"), weight=2.0):
    return trends.Hot(name, interest, tuple(words_), weight, "google")


def planned(count=400):
    people = [persona(n, 주간_게시수="14", 하루_댓글수="2") for n in range(count)]
    return people, scenario.plan(people, SATURDAY, set(), 1, 0, 0, 1)


def test_trends_change_only_what_people_look_for_and_write_about():
    _, before = planned()
    _, after = planned()
    trends.mix(after, [hot()], 1, lambda *_: True)
    keep = lambda v: {k: v[k] for k in ("id", "start", "views", "tab")}  # noqa: E731
    assert [keep(v) for v in before] == [keep(v) for v in after]
    asked = [query for v in after for query in v["queries"]]
    share = sum(query in ("핸드드립", "원두 추천") for query in asked) / len(asked)
    usual = [query for v in before for query in v["queries"]]
    share -= sum(query in ("핸드드립", "원두 추천") for query in usual) / len(usual)
    assert 0.15 < share < 0.4
    wrote = [v["social"]["topic"] for v in after if v["social"]["post"]]
    assert 0.4 < wrote.count("핸드드립") / len(wrote) < 0.6
    _, again = planned()
    assert trends.mix(again, [hot()], 1, lambda *_: True) == after


def test_unrelated_people_follow_trends_less_and_unwritten_topics_are_skipped():
    _, other = planned()
    trends.mix(other, [hot(interest="GAME")], 1, lambda *_: True)
    wrote = [v["social"]["topic"] for v in other if v["social"]["post"]]
    assert 0 < wrote.count("핸드드립") / len(wrote) < 0.16
    _, none = planned()
    trends.mix(none, [hot()], 1, lambda *_: False)
    assert "핸드드립" not in {v["social"]["topic"] for v in none}


@pytest.mark.parametrize(
    ("term", "word", "same"),
    [
        ("겨울 캠핑 준비", "캠핑", True),
        ("help me", "LP", False),
        ("중고 lp 가격", "LP", True),
        ("원두추천", "원두 추천", True),
        ("탄핵", "캠핑", False),
    ],
)
def test_words_are_matched_whole(term, word, same):
    assert trends.mentions(term, word) is same


def test_news_never_becomes_a_topic(monkeypatch):
    day = SATURDAY
    marks = [
        trends.google_trends.Mark("google_trending", term, day, 2000)
        for term in ("캠핑장 화재", "등산 사고", "보드게임 추천", "김민수")
    ]
    monkeypatch.setattr(trends.google_trends, "google", lambda: marks)
    got = trends.gather(env={})
    assert [item["name"] for item in got["topics"]] == ["보드게임"] and got["asked"] == ["google"]


def test_naver_numbers_are_not_kept(monkeypatch):
    def ask(topic, last, headers):
        up = 3 if topic.name == "뜨개질" else 1
        return {last - timedelta(days=n): 12.345 * (up if n < 7 else 1) for n in range(14)}

    monkeypatch.setattr(trends.search_trend, "ask", ask)
    monkeypatch.setattr(trends.search_trend, "PAUSE_SECONDS", 0)
    monkeypatch.setattr(trends.google_trends, "google", lambda: (_ for _ in ()).throw(OSError()))
    got = trends.gather(env={"NAVER_API_KEY_ID": "a", "NAVER_API_KEY": "secret"})
    text = json.dumps(got, ensure_ascii=False)
    assert [item["name"] for item in got["topics"]] == ["뜨개질"]
    assert got["failed"] == ["google: OSError"]
    assert "secret" not in text and "12.3" not in text and "3.0" not in text


def test_old_trends_are_ignored_and_failures_keep_the_last(tmp_path, monkeypatch):
    now = datetime.now(UTC)
    old = {"made": (now - timedelta(hours=30)).isoformat(), "topics": [hot()._asdict()]}
    trends.write(tmp_path / "trends.json", old)
    monkeypatch.setattr(trends, "gather", lambda **_: {"failed": ["x"], "asked": ["x"]})
    trends.refresh(tmp_path, now)
    assert [item.name for item in trends.load(tmp_path, now)] == ["핸드드립"]
    assert trends.load(tmp_path, now + timedelta(hours=20)) == []
    (tmp_path / "trends.json").write_text("깨진 파일", encoding="utf-8")
    assert trends.load(tmp_path, now) == []


def test_everyone_has_an_ad_trait_and_shops_promote_once_a_day():
    people = live.plan_day.load("personas_v2.csv")
    traits = live.plan_day.load("ad_traits.csv")
    assert [p["persona_id"] for p in people] == [row["persona_id"] for row in traits]
    visits = scenario.plan(people[:150], SATURDAY, set(), 1, 0, 1, 1)
    scenario.add_ads(visits, people, traits)
    assert all(set(v["ads"]) == set(scenario.AD_KEYS) for v in visits)
    shops = Counter(v["account"] for v in visits if v.get("trade"))
    assert shops and set(shops.values()) == {1}


def test_disliking_ads_shows_in_the_numbers():
    """성향마다 1만 번. 평균 클릭률이 실제 피드 광고처럼 몇 % 안쪽인지도 본다."""
    traits = {row["광고_성향"]: row for row in live.plan_day.load("ad_traits.csv")}
    rng, rate = random.Random(1), {}
    for name, row in traits.items():
        rate[name] = sum(rng.random() < float(row["관심_클릭"]) for _ in range(10_000)) / 10_000
    assert rate["둘러보는 편"] > rate["필요할 때만"] > rate["그냥 지나침"] > rate["광고를 싫어함"]
    assert max(rate.values()) < 0.08
