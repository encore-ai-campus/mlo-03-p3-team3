import random
from collections import Counter
from datetime import timedelta

import pytest
from sqlalchemy import event, select, update
from sqlalchemy.orm import Session

from tests.helpers import signed_up
from tmi_sns.core.pagination import encode_ids
from tmi_sns.db.base import utcnow
from tmi_sns.modules.accounts.models import User
from tmi_sns.modules.feed import recommend
from tmi_sns.modules.posts.models import Post


def add_posts(engine, handle: str, n: int, days_old: float = 0, likes: int = 0) -> list[int]:
    """글쓰기 제한을 거치지 않고 글을 넣는다."""
    with Session(engine) as session:
        author = session.scalar(select(User.id).where(User.handle == handle))
        when = utcnow() - timedelta(days=days_old)
        rows = [
            Post(
                author_id=author, title=f"글 {i}", content="본문", like_count=likes, created_at=when
            )
            for i in range(n)
        ]
        session.add_all(rows)
        session.commit()
        return [row.id for row in rows]


def read(client, cursor=None, limit=20):
    params = {"tab": "recommended", "limit": limit}
    if cursor:
        params["cursor"] = cursor
    response = client.get("/api/feed", params=params)
    assert response.status_code == 200, response.text
    return response.json()


def all_ids(client) -> list[int]:
    page = read(client)
    ids = [item["id"] for item in page["items"]]
    while page["next_cursor"]:
        page = read(client, page["next_cursor"])
        ids += [item["id"] for item in page["items"]]
    return ids


def test_slots_split_twenty_places():
    assert Counter(recommend.SLOTS) == {"P": 8, "F": 6, "D": 6}


def test_author_multiplier_matches_reference_values():
    values = [round(recommend.author_multiplier(k), 3) for k in range(4)]
    assert values == [1.0, 0.625, 0.438, 0.344]


def test_scroll_has_no_duplicates_and_visits_differ(auth_client, client, engine):
    expected = add_posts(engine, "tester1", 60, likes=3)

    first, second = all_ids(client), all_ids(client)

    assert sorted(first) == sorted(second) == expected
    assert first != second


def test_order_is_kept_while_likes_change(auth_client, client, engine):
    add_posts(engine, "tester1", 40, likes=1)
    page = read(client)
    with Session(engine) as session:
        session.execute(update(Post).values(like_count=Post.id))
        session.commit()

    rest = read(client, page["next_cursor"])
    seen = {item["id"] for item in page["items"]}
    assert len(rest["items"]) == 20 and not seen & {item["id"] for item in rest["items"]}


def test_old_posts_without_likes_get_discovery_slots(auth_client, other_client, client, engine):
    """이관한 글처럼 최신순에서 밀리고 반응이 없는 글도 첫 화면에 나온다."""
    old = set(add_posts(engine, "tester2", 300, days_old=30))
    add_posts(engine, "tester1", 300, likes=5)

    first = [item["id"] for item in read(client)["items"]]

    assert len(old & set(first)) >= 6


def test_excludes_my_blocked_and_hidden_posts(auth_client, other_client, new_client, engine):
    signed_up(new_client(), "tester3")
    add_posts(engine, "tester1", 5, likes=1)
    add_posts(engine, "tester2", 5, likes=1)
    visible = add_posts(engine, "tester3", 5, likes=1)
    with Session(engine) as session:
        session.execute(update(Post).where(Post.id == visible[0]).values(status="hidden"))
        session.commit()
    auth_client.put("/api/users/tester2/block")

    assert sorted(all_ids(auth_client)) == visible[1:]


def test_cursor_cannot_reveal_hidden_posts(auth_client, client, engine):
    shown, hidden = add_posts(engine, "tester1", 2)
    with Session(engine) as session:
        session.execute(update(Post).where(Post.id == hidden).values(status="hidden"))
        session.commit()

    page = read(client, encode_ids([hidden, shown]))
    assert [item["id"] for item in page["items"]] == [shown]


@pytest.mark.parametrize("ids", [["1"], [True], [0], [2**63], list(range(1, 202))])
def test_rejects_bad_cursor(client, ids):
    params = {"tab": "recommended", "cursor": encode_ids(ids)}
    assert client.get("/api/feed", params=params).status_code == 422


def test_empty_service_returns_empty_page(client):
    assert read(client) == {"items": [], "next_cursor": None, "ads": []}


def test_popular_candidates_are_shared_between_requests(auth_client, client, engine):
    add_posts(engine, "tester1", 3, likes=1)
    queries = []
    listener = lambda *args: queries.append(args[2])  # noqa: E731
    event.listen(engine, "before_cursor_execute", listener)
    read(client)
    first = len(queries)
    read(client)
    assert len(queries) - first == first - 1


def test_arrange_uses_overlapping_post_once():
    pools = {"P": [3, 2, 1], "F": [1], "D": [4, 1]}
    assert sorted(recommend.arrange(pools)) == [1, 2, 3, 4]


def test_shuffle_spreads_authors():
    items = [recommend.Candidate(i, 1 if i <= 10 else i, 1.0) for i in range(1, 31)]
    order = recommend._shuffle(items, random.Random(1))[::-1]
    assert sum(i <= 10 for i in order[:15]) <= 3
