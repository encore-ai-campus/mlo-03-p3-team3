from datetime import timedelta

from sqlalchemy.orm import Session

from tests.search.test_search import approve_tags, create
from tmi_sns.db.base import utcnow
from tmi_sns.modules.posts.models import Post


def page(client, **kwargs):
    result = client.get(
        "/api/search", params={"scope": "posts", "q": "점심", "sort": "popular", **kwargs}
    )
    assert result.status_code == 200
    data = result.json()
    return [item["id"] for item in data["items"]], data["next_cursor"]


def test_popularity_does_not_displace_stronger_match(auth_client, engine, client):
    exact = create(auth_client, title="점심")
    partial = create(auth_client, title="점심 추천")
    tagged = create(auth_client, title="점심 메뉴", tags=["점심"])
    body = create(auth_client, title="일상", content="오늘 점심은?")
    approve_tags(engine, "점심")
    with Session(engine) as db:
        db.get(Post, exact).created_at -= timedelta(days=30)
        db.get(Post, tagged).comment_count = 50_000
        db.get(Post, body).like_count = 200_000
        db.commit()
    assert page(client)[0] == [exact, tagged, partial, body]
    assert page(client, sort="latest")[0] == [body, tagged, partial, exact]


def test_ties_and_visibility_checked_again_on_next_page(auth_client, other_client, engine):
    keep, edited, gone, hidden, first = [create(auth_client, title="점심") for _ in range(5)]
    blocked = create(other_client, title="점심 메뉴")
    with Session(engine) as db:
        now = utcnow()
        for pid in [keep, edited, gone, hidden, first]:
            db.get(Post, pid).created_at = now
        db.commit()
    ids, cursor = page(auth_client, limit=1)
    assert ids == [first] and cursor
    assert page(auth_client, limit=1)[0] == ids
    with Session(engine) as db:
        db.get(Post, hidden).status = "hidden"
        db.get(Post, gone).status = "deleted"
        db.get(Post, edited).title = "저녁"
        db.get(Post, keep).like_count = 500
        db.commit()
    assert auth_client.put("/api/users/tester2/block").is_success
    assert page(auth_client, cursor=cursor, limit=1) == ([keep], None)
    assert page(auth_client)[0] == [keep, first]
    assert blocked not in page(auth_client, sort="latest")[0]
