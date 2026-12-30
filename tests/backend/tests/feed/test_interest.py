"""회원의 관심도를 추천 순서와 내 관심 태그에 쓴다(#429)."""

import re
from pathlib import Path

import pytest
from sqlalchemy import event, select, text, update
from sqlalchemy.orm import Session

from tests.feed.test_recommend import add_posts, all_ids, read
from tmi_sns.core.config import load_settings, settings
from tmi_sns.modules.accounts.models import User
from tmi_sns.modules.feed import interest, recommend
from tmi_sns.modules.posts.models import Hashtag, Post, PostHashtag

ROOT = Path(__file__).resolve().parents[4]
SQL = ROOT / "database/migrations/033_add_user_interest_scores.sql"
URL = "/api/me/interest-tags"


def member(engine, handle: str) -> int:
    with Session(engine) as db:
        return db.scalar(select(User.id).where(User.handle == handle))


def tag(engine, name: str, *posts: int, status: str = "approved") -> int:
    with Session(engine) as db:
        made = Hashtag(name=name, display_name=name, review_status=status)
        db.add(made)
        db.flush()
        db.add_all(PostHashtag(post_id=post, hashtag_id=made.id) for post in posts)
        db.commit()
        return made.id


@pytest.fixture
def like(engine, tmp_path, monkeypatch):
    """SQLite에 분석 DB를 붙인다. 표의 열은 실제 SQL에서 가져온다."""

    def attach(connection, _record) -> None:
        connection.execute(f"ATTACH '{tmp_path / 'analytics.db'}' AS tmi_admin")

    event.listen(engine, "connect", attach)
    engine.dispose()
    columns = re.findall(r"^    `(\w+)`", SQL.read_text(encoding="utf-8"), re.M)
    with engine.begin() as db:
        db.execute(text(f"CREATE TABLE tmi_admin.user_interest_scores ({', '.join(columns)})"))
    monkeypatch.setattr(settings, "feed_interest_percent", 50)

    def add(user: int, kind: str, number: int, score: float, interested: int = 5) -> None:
        with engine.begin() as db:
            db.execute(
                text(
                    "INSERT INTO tmi_admin.user_interest_scores VALUES "
                    "(:user, :kind, :number, 10, :interested, :score, '2026-12-30')"
                ),
                {"user": user, "kind": kind, "number": number}
                | {"interested": interested, "score": score},
            )

    return add


def weights(engine, handle: str, posts: dict) -> dict:
    with Session(engine) as db:
        viewer = db.scalar(select(User).where(User.handle == handle))
        return interest.multipliers(db, interest.load(db, viewer), posts)


def test_the_strongest_interest_of_the_author_and_tags_is_used(auth_client, engine, like):
    a, b, c, d = add_posts(engine, "tester1", 4)
    trip, food = tag(engine, "여행", a, b), tag(engine, "음식", b)
    me = member(engine, "tester1")
    like(me, "author", 7, 0.2)
    like(me, "tag", trip, 0.4)
    like(me, "tag", food, -0.6)
    like(me + 1, "tag", trip, -1)  # 다른 회원의 관심은 쓰지 않는다.

    found = weights(engine, "tester1", {a: 7, b: 7, c: 7, d: 8})

    assert found == pytest.approx({a: 1.2, b: 0.7, c: 1.1})


def test_members_see_different_orders_and_everything_stays(
    auth_client, other_client, engine, like, monkeypatch
):
    posts = add_posts(engine, "tester1", 40, likes=3)
    liked = tag(engine, "여행", *posts[:5])
    like(member(engine, "tester2"), "tag", liked, 1.0)

    def average_place(client) -> float:
        orders = [all_ids(client) for _ in range(15)]
        assert all(sorted(order) == posts for order in orders)
        return sum(order.index(post) for order in orders for post in posts[:5]) / 75

    before = average_place(other_client)
    monkeypatch.setattr(settings, "feed_interest_percent", 0)
    plain = average_place(other_client)
    assert before < plain - 3


def test_posts_already_seen_come_after_the_rest(auth_client, other_client, engine, like):
    posts = add_posts(engine, "tester1", 40, likes=3)
    for post in posts[:15]:
        like(member(engine, "tester2"), "post", post, 0.5)
    order = all_ids(other_client)
    assert sorted(order) == posts  # 지우지 않는다.
    assert set(order[-15:]) == set(posts[:15])


def test_old_popular_posts_of_my_tags_fill_the_popular_slots(
    auth_client, other_client, engine, like, monkeypatch
):
    old = add_posts(engine, "tester1", 30, days_old=60, likes=9)
    trip = tag(engine, "여행", *old[:10])
    food = tag(engine, "음식", *old[10:20])
    me = member(engine, "tester2")
    like(me, "tag", trip, 0.4)
    like(me, "tag", food, -0.4)
    like(me, "post", old[0], 0.4)
    sent = []
    monkeypatch.setattr(recommend, "log_event", lambda *args, **_: sent.append(args[3]))
    page = read(other_client, limit=50)
    why = dict(zip(sent[0]["post_ids"], sent[0]["candidate_sources"], strict=True))
    popular = {post for post, source in why.items() if source == "popular" and post != old[0]}
    assert popular and popular <= set(old[1:10])  # 나머지는 발굴 자리에서 먼저 나왔다.
    assert page["items"][-1]["id"] == old[0]


def test_the_ratio_is_recorded_only_when_it_is_used(
    auth_client, other_client, engine, like, monkeypatch
):
    add_posts(engine, "tester2", 1)
    sent = []
    monkeypatch.setattr(recommend, "log_event", lambda *args, **_: sent.append(args[3]))
    read(auth_client)
    monkeypatch.setattr(settings, "feed_interest_percent", 0)
    read(auth_client)
    versions = [row["ranker_version"] for row in sent]
    assert versions == ["slots-1/dwell-0/interest-50", "slots-1/dwell-0"]


def test_turned_off_or_a_guest_reads_nothing(auth_client, client, engine, like, monkeypatch):
    posts = add_posts(engine, "tester1", 2)
    monkeypatch.setattr(interest, "_rows", lambda *_: pytest.fail("읽지 않아야 한다"))
    with Session(engine) as db:
        assert interest.multipliers(db, interest.load(db, None), {posts[0]: 1}) == {}
    monkeypatch.setattr(settings, "feed_interest_percent", 0)
    assert weights(engine, "tester1", {posts[0]: 1}) == {}


def test_missing_table_keeps_the_feed_and_hides_the_tags(
    auth_client, other_client, engine, monkeypatch, caplog
):
    posts = add_posts(engine, "tester1", 3, likes=3)
    monkeypatch.setattr(settings, "feed_interest_percent", 50)
    assert sorted(item["id"] for item in read(other_client)["items"]) == posts
    assert "관심도를 읽지 못해" in caplog.text
    assert other_client.get(URL).json() == {"items": []}


@pytest.mark.parametrize(("value", "ok"), [("", True), ("50", True), ("-1", False), ("51", False)])
def test_percent_is_checked_at_start(monkeypatch, value, ok):
    monkeypatch.setenv("FEED_INTEREST_PERCENT", value)
    if ok:
        assert load_settings().feed_interest_percent == int(value or 0)
    else:
        with pytest.raises(RuntimeError, match="FEED_INTEREST_PERCENT"):
            load_settings()


# ---- 내 관심 태그 ----


def names(client) -> list[str]:
    response = client.get(URL)
    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "private, no-store"
    return [item["name"] for item in response.json()["items"]]


def test_my_tags_are_mine_and_in_order(auth_client, other_client, engine, like):
    [post] = add_posts(engine, "tester1", 1)
    me = member(engine, "tester2")
    for n in range(6):
        like(me, "tag", tag(engine, f"태그{n}", post), 0.1 * (n + 1))
    like(me, "tag", tag(engine, "싫은것", post), -0.5)
    like(me, "tag", tag(engine, "한번", post), 0.9, interested=1)
    like(me, "author", 1, 0.9)

    assert names(other_client) == ["태그5", "태그4", "태그3", "태그2", "태그1"]
    assert names(auth_client) == []


def test_only_approved_tags_with_a_visible_post(auth_client, other_client, engine, like):
    shown, hidden = add_posts(engine, "tester1", 2)
    with Session(engine) as db:
        db.execute(update(Post).where(Post.id == hidden).values(status="hidden"))
        db.commit()
    me = member(engine, "tester2")
    for name, post, status in (
        ("공개", shown, "approved"),
        ("대기", shown, "pending"),
        ("거절", shown, "rejected"),
        ("숨긴글", hidden, "approved"),
    ):
        like(me, "tag", tag(engine, name, post, status=status), 0.5)
    assert names(other_client) == ["공개"]
    assert other_client.put("/api/users/tester1/block").status_code == 204
    assert names(other_client) == []


def test_guests_have_no_tags(client):
    assert client.get(URL).status_code == 401
