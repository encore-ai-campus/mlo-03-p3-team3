"""회원의 관심도를 추천 순서와 내 관심 태그에 쓴다(#429)."""

import re
from pathlib import Path

import pytest
from sqlalchemy import event, select, text, update
from sqlalchemy.orm import Session

from tests.feed.test_recommend import add_posts, all_ids, read
from tests.helpers import signed_up
from tmi_sns.core.config import Settings, load_settings, settings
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
    monkeypatch.setattr(interest, "RARE", 1.01)  # 글이 몇 개뿐이라 흔한 태그로 보이지 않게 한다.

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
        taste = interest.load(db, viewer)
        return interest.multipliers(taste, posts, interest.tags_of(db, taste, posts))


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


def test_common_tags_count_less(auth_client, engine, like, monkeypatch):
    posts = add_posts(engine, "tester1", 100)
    monkeypatch.setattr(interest, "RARE", 50)
    me = member(engine, "tester1")
    daily, coffee = tag(engine, "일상", *posts[:50]), tag(engine, "커피", *posts[50:52])
    boring = tag(engine, "싫은것", *posts[52:])
    for number, score in ((daily, 0.6), (coffee, 0.6), (boring, -0.6)):
        like(me, "tag", number, score)
    with Session(engine) as db:
        tags = interest.load(db, db.get(User, me)).tags
    assert tags[coffee] == pytest.approx(0.6)
    assert tags[daily] == pytest.approx(0.6 * 0.177, abs=0.001)
    assert tags[boring] == -0.6  # 관심 없는 태그는 그대로 내린다.


def test_new_posts_without_reactions_in_my_tags_get_places(auth_client, other_client, engine, like):
    """발굴 자리의 대부분은 내 관심 태그의 새 글이다. 무작위로는 거의 나오지 않는다."""
    mine = add_posts(engine, "tester1", 12, days_old=3)
    add_posts(engine, "tester1", 400, days_old=3)
    me = member(engine, "tester2")
    for n in range(4):
        like(me, "tag", tag(engine, f"태그{n}", *mine[n * 3 : n * 3 + 3]), 0.5)
    first = [item["id"] for item in read(other_client)["items"]]
    assert len(set(first) & set(mine)) >= 3


def new_in_my_tags(db, me: int) -> list:
    tags, _ = recommend._taste_tags(db, interest.load(db, db.get(User, me)))
    seen = interest.load(db, db.get(User, me)).seen
    return recommend._new_in_tags(db, tags, seen, recommend.TASTE_NEW_PER_TAG)


def test_a_busy_tag_leaves_room_for_the_others(auth_client, engine, like):
    quiet = add_posts(engine, "tester1", 3)
    busy = add_posts(engine, "tester1", 200)
    me = member(engine, "tester1")
    for name, posts in (("조용한", quiet), ("많은", busy)):
        like(me, "tag", tag(engine, name, *posts), 0.5)
    with Session(engine) as db:
        found = new_in_my_tags(db, me)
    assert {c.id for c in found} == {*quiet, *busy[-recommend.TASTE_NEW_PER_TAG :]}


def test_only_the_strongest_tags_fill_the_interest_places(auth_client, other_client, engine, like):
    posts = add_posts(engine, "tester2", recommend.TASTE_TAGS + 2)
    me = member(engine, "tester1")
    for n, post in enumerate(posts):
        like(me, "tag", tag(engine, f"태그{n}", post), 0.01 * (n + 1))
    with Session(engine) as db:
        found = new_in_my_tags(db, me)
    assert {c.id for c in found} == set(posts[2:])


def test_the_first_post_has_a_tag_shown_on_the_screen(
    auth_client, other_client, new_client, engine, like
):
    """첫 글은 화면의 "내 관심 태그"가 달리고 아직 보지 않은 글이다."""
    shown = add_posts(engine, "tester2", 4)
    hidden = add_posts(engine, "tester2", 40)
    add_posts(engine, "tester2", 30, likes=5)
    me = member(engine, "tester1")
    like(me, "tag", tag(engine, "러닝", *shown), 0.3)
    like(me, "tag", tag(engine, "우연", *hidden), 0.9, interested=1)  # 한 번만 관심을 보였다
    like(me, "post", shown[0], 0)
    assert names(auth_client) == ["러닝"]
    firsts = {read(auth_client)["items"][0]["id"] for _ in range(25)}
    assert firsts == set(shown[1:])  # 들어올 때마다 섞여 한 글만 나오지 않는다
    guest = read(new_client())["items"][0]
    assert guest["id"] not in {*shown, *hidden}


def test_seen_posts_do_not_use_up_the_new_posts_of_a_tag(auth_client, other_client, engine, like):
    posts = add_posts(engine, "tester2", recommend.TASTE_NEW_PER_TAG + 3)
    add_posts(engine, "tester2", 1)  # 모든 글에 달린 태그는 세지 않는다
    me = member(engine, "tester1")
    like(me, "tag", tag(engine, "러닝", *posts), 0.3)
    for post in posts[-3:]:
        like(me, "post", post, 0)
    with Session(engine) as db:
        found = new_in_my_tags(db, me)
    assert {c.id for c in found} == set(posts[:-3])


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
    assert versions == ["slots-3/dwell-0/interest-50", "slots-3/dwell-0"]


def test_turned_off_or_a_guest_reads_nothing(auth_client, client, engine, like, monkeypatch):
    posts = add_posts(engine, "tester1", 2)
    monkeypatch.setattr(interest, "_rows", lambda *_: pytest.fail("읽지 않아야 한다"))
    with Session(engine) as db:
        assert interest.load(db, None) == ({}, {}, set(), frozenset())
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


@pytest.mark.parametrize(
    ("value", "ok"), [("", True), ("0", True), ("50", True), ("-1", False), ("51", False)]
)
def test_percent_is_checked_at_start(monkeypatch, value, ok):
    monkeypatch.setenv("FEED_INTEREST_PERCENT", value)
    if ok:
        assert load_settings().feed_interest_percent == int(value or 10)
    else:
        with pytest.raises(RuntimeError, match="FEED_INTEREST_PERCENT"):
            load_settings()


def test_interest_is_on_by_default(monkeypatch):
    monkeypatch.delenv("FEED_INTEREST_PERCENT", raising=False)
    assert load_settings().feed_interest_percent == 10
    assert Settings.feed_interest_percent == 10


# ---- 내가 쓴 글의 태그 ----


def tags_known(engine, handle: str) -> dict[int, float]:
    with Session(engine) as db:
        return interest.load(db, db.scalar(select(User).where(User.handle == handle))).tags


def test_tags_i_write_about_are_interests(auth_client, other_client, engine, like):
    recent = add_posts(engine, "tester1", 5)
    [old] = add_posts(engine, "tester1", 1, days_old=29)
    [hidden, theirs] = add_posts(engine, "tester1", 1) + add_posts(engine, "tester2", 1)
    with Session(engine) as db:
        db.execute(update(Post).where(Post.id == hidden).values(status="hidden"))
        db.commit()
    me = member(engine, "tester1")
    coffee, loved, disliked = (
        tag(engine, name, post)
        for name, post in zip(("커피", "산책", "일상"), recent, strict=False)
    )
    tag(engine, interest.SOURCE_TAG, recent[3])
    for name, post in (("옛글", old), ("숨긴글", hidden), ("남의글", theirs)):
        tag(engine, name, post)
    like(me, "tag", loved, 0.6)
    like(me, "tag", disliked, -0.3)  # 쓰기는 했지만 남의 글은 넘긴다.

    assert tags_known(engine, "tester1") == pytest.approx(
        {coffee: 0.6, loved: 0.6, disliked: -0.3}  # 쓴 글의 태그는 가장 높은 관심과 같다.
    )


def test_a_new_member_gets_recommendations_from_one_post(auth_client, other_client, engine, like):
    """본 기록이 없는 회원도 글 하나를 쓰면 같은 태그의 글을 받는다."""
    [mine] = add_posts(engine, "tester2", 1)
    same = add_posts(engine, "tester1", 6, days_old=3)
    add_posts(engine, "tester1", 400, days_old=3)
    tag(engine, "커피", mine, *same)

    first = {item["id"] for item in read(other_client)["items"]}

    assert len(first & set(same)) >= 3 and mine not in first
    assert names(other_client) == ["커피"]


def test_turned_off_ignores_what_i_write(auth_client, engine, like, monkeypatch):
    [post] = add_posts(engine, "tester1", 1)
    tag(engine, "커피", post)
    monkeypatch.setattr(settings, "feed_interest_percent", 0)
    assert tags_known(engine, "tester1") == {}
    assert names(auth_client) == []


# ---- 내 관심 태그 ----


def names(client) -> list[str]:
    response = client.get(URL)
    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "private, no-store"
    return [item["name"] for item in response.json()["items"]]


def test_my_tags_are_mine_and_in_order(auth_client, other_client, new_client, engine, like):
    [post] = add_posts(engine, "tester1", 1)
    me = member(engine, "tester2")
    for n in range(6):
        like(me, "tag", tag(engine, f"태그{n}", post), 0.1 * (n + 1))
    like(me, "tag", tag(engine, "싫은것", post), -0.5)
    like(me, "tag", tag(engine, "한번", post), 0.9, interested=1)
    like(me, "author", 1, 0.9)

    assert names(other_client) == ["태그5", "태그4", "태그3", "태그2", "태그1", "태그0"]
    assert names(signed_up(new_client(), "tester3")) == []


def test_all_but_rejected_tags_with_a_visible_post(auth_client, other_client, engine, like):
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
    assert names(other_client) == ["공개", "대기"]
    assert other_client.put("/api/users/tester1/block").status_code == 204
    assert names(other_client) == []


def test_guests_have_no_tags(client):
    assert client.get(URL).status_code == 401
