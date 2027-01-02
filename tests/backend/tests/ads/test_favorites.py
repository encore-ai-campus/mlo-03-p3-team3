"""관심사 광고 실험: 남보다 자주 좋아요한 주제의 광고가 가장 먼저 나온다."""

from datetime import timedelta

import pytest
from sqlalchemy.orm import Session

from tests.ads.test_serving import add_posts, ads, ads_on, brand, make_ad  # noqa: F401
from tmi_sns.core.config import load_settings, settings
from tmi_sns.db.base import utcnow
from tmi_sns.modules.accounts.models import User
from tmi_sns.modules.ads import favorites, serving
from tmi_sns.modules.posts.models import Hashtag, Post, PostHashtag, PostLike


@pytest.fixture(autouse=True)
def trial_on(ads_on, monkeypatch):  # noqa: F811
    monkeypatch.setattr(settings, "ad_like_ratio_percent", 100)
    favorites.usual_shares.clear()
    yield
    favorites.usual_shares.clear()


def liked_posts(engine, handle: str, liked: dict[str, tuple[int, int]], days: int = 1) -> None:
    """태그마다 (내가 좋아요한 글 수, 모든 회원의 좋아요 수)."""
    with Session(engine) as db:
        me = db.query(User.id).filter(User.handle == handle).scalar()
        for name, (mine, everyone) in liked.items():
            tag = Hashtag(name=name, display_name=name)
            posts = [Post(author_id=me, title=name, content="본문") for _ in range(max(1, mine))]
            posts[0].like_count = everyone
            db.add_all([tag, *posts])
            db.flush()
            for post in posts:
                db.add(PostHashtag(post_id=post.id, hashtag_id=tag.id, position=0))
            at = utcnow() - timedelta(days=days)
            db.add_all(PostLike(post_id=p.id, user_id=me, created_at=at) for p in posts[:mine])
        db.commit()


def me(engine) -> int:
    with Session(engine) as db:
        return db.query(User.id).filter(User.handle == "tester1").scalar()


def choices(engine, user_id: int) -> dict[int, int | None]:
    now = utcnow()
    with Session(engine) as db:
        found = serving._eligible(db, user_id, True, now.date(), 23, now)
    return {c.creative_id: tag for c, tag in found}


def test_topics_liked_more_than_others_come_first(auth_client, make_ad, engine):  # noqa: F811
    # 모두가 누르는 "일상"은 나도 눌렀을 뿐이고, "필름"은 남보다 훨씬 자주 눌렀다.
    liked_posts(engine, "tester1", {"일상": (4, 900), "필름": (6, 50), "낚시": (0, 50)})
    usual, film, never = (make_ad(tag=name) for name in ("일상", "필름", "낚시"))
    everyone = make_ad()
    made = choices(engine, me(engine))
    # 고르지 않은 광고의 순서는 전과 같다: 한 번이라도 좋아한 것, 모두에게 내는 것, 나머지.
    assert list(made) == [film, usual, everyone, never]
    assert made[film] is not None and made[usual] is not None and made[never] is None


def test_at_most_five_topics_come_first(auth_client, make_ad, engine):  # noqa: F811
    names = [f"주제{n}" for n in range(7)]
    liked_posts(
        engine, "tester1", {name: (2 + n, 1) for n, name in enumerate(names)} | {"남": (0, 999)}
    )
    made = {name: make_ad(tag=name) for name in names}
    first = list(choices(engine, me(engine)))[: favorites.MOST]
    assert sorted(first) == sorted(made[name] for name in names[2:])


def test_old_likes_are_not_counted(auth_client, make_ad, engine):  # noqa: F811
    liked_posts(engine, "tester1", {"필름": (6, 6), "남": (0, 999)}, days=serving.INTEREST_DAYS + 1)
    film = make_ad(tag="필름")
    assert choices(engine, me(engine)) == {film: None}


def test_member_without_likes_still_sees_ads(auth_client, make_ad, engine):  # noqa: F811
    liked_posts(engine, "tester1", {"필름": (0, 50)})
    film = make_ad(tag="필름")
    assert [ad["creative"]["id"] for ad in ads(auth_client)] == [film]


def test_same_member_stays_on_one_side(monkeypatch):
    monkeypatch.setattr(settings, "ad_like_ratio_percent", 50)
    sides = [favorites.in_trial(user) for user in range(1, 4001)]
    assert sides == [favorites.in_trial(user) for user in range(1, 4001)]
    assert 0.47 < sum(sides) / len(sides) < 0.53
    for percent, side in ((0, False), (100, True)):
        monkeypatch.setattr(settings, "ad_like_ratio_percent", percent)
        assert {favorites.in_trial(user) for user in range(1, 200)} == {side}


@pytest.mark.parametrize(("value", "ok"), [("", True), ("0", True), ("100", True), ("101", False)])
def test_percent_is_checked_at_start(monkeypatch, value, ok):
    monkeypatch.setenv("AD_LIKE_RATIO_PERCENT", value)
    if ok:
        assert load_settings().ad_like_ratio_percent == int(value or 50)
    else:
        with pytest.raises(RuntimeError, match="AD_LIKE_RATIO_PERCENT"):
            load_settings()
