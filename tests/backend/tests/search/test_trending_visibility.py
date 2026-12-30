"""인기 태그도 조회자가 볼 수 있는 지난 24시간의 공개 글만 센다 (#472)."""

from datetime import datetime, timedelta

from sqlalchemy import update
from sqlalchemy.orm import Session

from tests.search.test_search import approve_tags, create
from tmi_sns.modules.posts.models import Hashtag, Post
from tmi_sns.modules.search import service

URL = "/api/trends/tags"


def items(client):
    response = client.get(URL)
    assert response.status_code == 200
    return {r["name"]: r["post_count_24h"] for r in response.json()["items"]}


def test_counts_are_viewer_specific_before_limit(
    auth_client, other_client, client, engine, monkeypatch
):
    create(auth_client, tags=["산책", "공원"])
    create(other_client, tags=["산책", "카페"])
    create(other_client, tags=["카페"])
    approve_tags(engine, "산책", "공원", "카페")
    assert items(client) == {"산책": 2, "공원": 1, "카페": 2}
    assert auth_client.put("/api/users/tester2/block").status_code == 204
    assert items(auth_client) == {"산책": 1, "공원": 1}
    assert items(other_client) == {"산책": 1, "카페": 2}
    assert items(client)["카페"] == 2
    monkeypatch.setattr(service, "TREND_TAG_LIMIT", 1)
    assert items(auth_client) == {"공원": 1}
    assert items(other_client) == {"카페": 2}
    assert auth_client.delete("/api/users/tester2/block").status_code == 204
    assert items(auth_client) == items(client)
    for viewer in (auth_client, client):
        assert "no-store" in viewer.get(URL).headers["cache-control"]


def test_approved_active_tag_in_last_day_only(
    auth_client, other_client, client, engine, monkeypatch
):
    now = datetime(2026, 12, 29, 15)
    tags = ["기준", "과거", "미래", "숨김", "삭제", "반려"]
    records = [
        create(auth_client if i < 3 else other_client, tags=[tag]) for i, tag in enumerate(tags)
    ]
    approve_tags(engine, *tags)
    with Session(engine) as db:
        for i, age in enumerate((86400, 86401, -1, 1, 1, 1)):
            db.execute(
                update(Post)
                .where(Post.id == records[i])
                .values(
                    created_at=now - timedelta(seconds=age),
                    status={3: "hidden", 4: "deleted"}.get(i, "active"),
                )
            )
        db.execute(update(Hashtag).where(Hashtag.name == "반려").values(review_status="rejected"))
        db.commit()
    monkeypatch.setattr(service, "utcnow", lambda: now)
    assert items(client) == {"기준": 1}
