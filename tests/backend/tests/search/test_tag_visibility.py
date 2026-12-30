"""검색 결과에 포함되는 태그와 건수는 조회자가 볼 수 있는 글을 기준으로 한다 (#447)."""

import pytest
from sqlalchemy import update
from sqlalchemy.orm import Session

from tests.search.test_search import approve_tags, create, search
from tmi_sns.modules.posts.models import Hashtag, Post, PostHashtag


@pytest.mark.parametrize("scope", ["all", "tags"])
def test_tag_counts_respect_either_direction_of_block(
    auth_client, other_client, client, engine, scope
):
    create(auth_client, tags=["커피", "커피집"])
    create(other_client, tags=["커피", "커피차"])
    approve_tags(engine, "커피", "커피집", "커피차")

    def tags(viewer):
        body = search(viewer, q="커피", scope=scope)
        rows = body["sections"]["tags"] if scope == "all" else body["items"]
        assert body["counts"]["tags"] == len(rows)
        return {row["name"]: row["post_count"] for row in rows}

    assert auth_client.put("/api/users/tester2/block").status_code == 204
    assert tags(auth_client) == {"커피": 1, "커피집": 1}
    assert tags(other_client) == {"커피": 1, "커피차": 1}
    assert tags(client) == {"커피": 2, "커피집": 1, "커피차": 1}
    assert auth_client.delete("/api/users/tester2/block").status_code == 204
    assert tags(auth_client) == tags(client)


def test_filter_before_ranking_and_limit(auth_client, other_client, engine):
    create(auth_client, tags=["커피", "커피집", "커피차"])
    create(auth_client, tags=["커피집"])
    for _ in range(2):
        create(other_client, tags=["커피"])
    hidden = create(auth_client, tags=["커피"])
    deleted = create(auth_client, tags=["커피"])
    with Session(engine) as db:
        db.execute(update(Post).where(Post.id == hidden).values(status="hidden"))
        db.execute(update(Post).where(Post.id == deleted).values(status="deleted"))
        db.execute(update(Hashtag).where(Hashtag.name == "커피차").values(review_status="rejected"))
        db.commit()

    auth_client.put("/api/users/tester2/block")
    body = search(auth_client, q="커피", scope="tags", limit=1)
    assert body["items"] == [{"name": "커피집", "post_count": 2}]
    assert body["counts"]["tags"] == 2


def test_blocked_tag_does_not_trigger_count_cap(auth_client, other_client, engine):
    visible, blocked = create(auth_client), create(other_client)
    with Session(engine) as db:
        tags = [Hashtag(name=f"커피{i}", display_name=f"커피{i}") for i in range(101)]
        db.add_all(tags)
        db.flush()
        db.add_all(PostHashtag(post_id=visible, hashtag_id=tag.id) for tag in tags[:100])
        db.add(PostHashtag(post_id=blocked, hashtag_id=tags[100].id))
        db.commit()

    assert search(auth_client, q="커피", scope="tags")["counts_capped"] == ["tags"]
    auth_client.put("/api/users/tester2/block")
    body = search(auth_client, q="커피", scope="tags")
    assert body["counts"]["tags"] == 100
    assert body["counts_capped"] == []


def test_no_blocked_only_tag_in_empty_result_suggestions(auth_client, other_client, engine):
    create(other_client, tags=["커피차"])
    create(auth_client, tags=["맛집"])
    approve_tags(engine, "커피차", "맛집")
    auth_client.put("/api/users/tester2/block")

    body = search(auth_client, q="커피차", scope="tags")
    assert body["items"] == [] and body["counts"]["tags"] == 0
    assert body["suggestions"]["tags"] == ["맛집"]
