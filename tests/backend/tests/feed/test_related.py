"""자주 함께 달린 태그를 구한다(#429)."""

import pytest
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from tests.feed.test_interest import like, member, tag  # noqa: F401
from tests.feed.test_recommend import add_posts
from tests.helpers import signed_up
from tmi_sns.modules.accounts.models import User
from tmi_sns.modules.feed import interest, recommend, related


@pytest.fixture
def writers(auth_client, other_client, new_client) -> tuple[str, ...]:
    signed_up(new_client(), "tester3")
    return "tester1", "tester2", "tester3"


def near(engine) -> dict[int, list[int]]:
    with Session(engine) as db:
        return related.RelatedTags().get(db)


def test_tags_many_people_use_together_are_related(writers, engine, monkeypatch):
    monkeypatch.setattr(related, "COMMON", 1)
    each = [add_posts(engine, who, 2) for who in writers]
    both = [posts[0] for posts in each]
    cat, pet = tag(engine, "고양이", *both), tag(engine, "반려동물", *both, each[0][1])
    alone = tag(engine, "혼자쓰는태그", *each[0])  # 한 사람만 같이 썼다
    found = near(engine)
    assert found == {cat: [pet], pet: [cat]}
    assert alone not in found


def test_common_tags_and_the_source_tag_are_not_related(writers, engine, monkeypatch):
    monkeypatch.setattr(related, "COMMON", 0.5)
    each = [add_posts(engine, who, 2) for who in writers]
    both = [posts[0] for posts in each]
    cat = tag(engine, "고양이", *both)
    daily = tag(engine, "일상", *sum(each, []))  # 글의 절반보다 많이 달렸다
    source = tag(engine, interest.SOURCE_TAG, *both)
    found = near(engine)
    assert daily not in found.get(cat, []) and source not in found.get(cat, [])


def test_related_tags_i_dislike_are_left_out(writers, engine, like, monkeypatch):  # noqa: F811
    me = member(engine, "tester1")
    monkeypatch.setattr(recommend.related_tags, "get", lambda db: {1: [2, 3, 4]})
    like(me, "tag", 1, 0.3)
    like(me, "tag", 2, -0.2)
    add_posts(engine, "tester2", 1)
    with Session(engine) as db:
        tags, others = recommend._taste_tags(db, interest.load(db, db.get(User, me)))
    assert tags == [1] and others == [3, 4]


def test_they_are_kept_for_a_while_and_survive_a_failure(writers, engine, monkeypatch):
    calls = []

    def load(db):
        calls.append(1)
        if len(calls) > 1:
            raise OperationalError("", {}, Exception())
        return {1: [2]}

    monkeypatch.setattr(related, "_load", load)
    cache = related.RelatedTags()
    assert cache.get(None) == cache.get(None) == {1: [2]} and len(calls) == 1
    cache._expires = 0
    assert cache.get(None) == {1: [2]} and len(calls) == 2
