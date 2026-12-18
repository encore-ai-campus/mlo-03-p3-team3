import pytest
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.modules.events.models import EventOutbox
from app.modules.posts.models import Hashtag, Post
from app.modules.search.models import SearchKeyword
from app.modules.search.service import normalize_query
from tests.helpers import signed_up


def create(client, title="제목", content="본문", tags=None) -> int:
    body = {"title": title, "content": content, "tags": tags or []}
    response = client.post("/api/posts", json=body)
    assert response.status_code == 201
    return response.json()["id"]


def approve_tags(engine, *names: str) -> None:
    with Session(engine) as session:
        session.execute(
            update(Hashtag).where(Hashtag.name.in_(names)).values(review_status="approved")
        )
        session.commit()


@pytest.mark.parametrize(
    ("raw", "expected"), [("  점심   맛집 ", "점심 맛집"), ("ＬＵＮＣＨ", "lunch")]
)
def test_normalize_query(raw, expected):
    assert normalize_query(raw) == expected


@pytest.mark.parametrize("raw", ["   ", "x" * 51])
def test_normalize_query_rejects_bad_length(raw):
    with pytest.raises(AppError):
        normalize_query(raw)


def test_search_posts_scope_pages_and_counts(auth_client, client):
    ids = [create(auth_client, title=f"점심 메뉴 {i}") for i in range(3)]
    create(auth_client, title="저녁", content="저녁 이야기")

    first = client.get("/api/search", params={"q": "점심", "scope": "posts", "limit": 2}).json()
    second = client.get(
        "/api/search",
        params={"q": "점심", "scope": "posts", "limit": 2, "cursor": first["next_cursor"]},
    ).json()

    assert [p["id"] for p in first["items"] + second["items"]] == sorted(ids, reverse=True)
    assert first["counts"]["posts"] == 3 and first["suggestions"] is None
    assert first["search_id"] != second["search_id"]


def test_search_all_returns_sections(auth_client, client):
    create(auth_client, title="점심 먹자", tags=["점심"])

    body = client.get("/api/search", params={"q": "점심"}).json()

    assert body["scope"] == "all" and body["items"] == []
    assert len(body["sections"]["posts"]) == 1
    assert body["sections"]["tags"] == [{"name": "점심", "post_count": 1}]


def test_search_users_by_handle_prefix_and_nickname(auth_client, new_client, client):
    signed_up(new_client(), "lunch_lover")

    by_handle = client.get("/api/search", params={"q": "lunch", "scope": "users"}).json()
    by_nickname = client.get("/api/search", params={"q": "닉네임 tester", "scope": "users"}).json()

    assert [u["handle"] for u in by_handle["items"]] == ["lunch_lover"]
    assert [u["handle"] for u in by_nickname["items"]] == ["tester1"]
    assert "email" not in str(by_handle)


def test_search_treats_like_wildcards_literally(auth_client, client):
    create(auth_client, title="100% 만족")
    create(auth_client, title="1000 만족")

    body = client.get("/api/search", params={"q": "100%", "scope": "posts"}).json()
    assert body["counts"]["posts"] == 1


def test_search_respects_blocks(auth_client, other_client):
    create(other_client, title="점심 공유")
    auth_client.put("/api/users/tester2/block")

    body = auth_client.get("/api/search", params={"q": "점심"}).json()
    assert body["counts"] == {"posts": 0, "users": 0, "tags": 0}
    tester = auth_client.get("/api/search", params={"q": "tester", "scope": "users"}).json()
    assert [u["handle"] for u in tester["items"]] == ["tester1"]


def test_empty_result_suggests_approved_tags(auth_client, client, engine):
    create(auth_client, tags=["맛집", "카페"])
    approve_tags(engine, "맛집")

    body = client.get("/api/search", params={"q": "없는말", "scope": "posts"}).json()
    assert body["items"] == [] and body["suggestions"] == {"tags": ["맛집"]}


def test_search_records_keyword_without_raw_query(client, engine):
    client.get("/api/search", params={"q": "  Secret  Term "})
    client.get("/api/search", params={"q": "secret term"})

    with Session(engine) as session:
        keywords = session.scalars(select(SearchKeyword)).all()
        assert [k.normalized for k in keywords] == ["secret term"]
        assert keywords[0].review_status == "pending"
        events = session.scalars(
            select(EventOutbox).where(EventOutbox.event_type == "search.completed")
        ).all()
        assert len(events) == 2
        assert all("secret" not in str(e.payload).lower() for e in events)
        assert events[0].payload["keyword_id"] == keywords[0].id


def test_search_validates_input(client):
    assert client.get("/api/search").status_code == 422
    assert client.get("/api/search", params={"q": "x", "scope": "everything"}).status_code == 422
    response = client.get("/api/search", params={"q": "   "})
    assert response.status_code == 422


def test_search_is_rate_limited(client):
    for _ in range(60):
        assert client.get("/api/search", params={"q": "a"}).status_code == 200
    assert client.get("/api/search", params={"q": "a"}).status_code == 429


# ---- 공개 트렌드 ----


def test_trend_tags_show_only_approved_recent_tags(auth_client, client, engine):
    create(auth_client, tags=["맛집"])
    create(auth_client, tags=["맛집", "카페"])
    create(auth_client, tags=["비밀"])
    approve_tags(engine, "맛집", "카페")
    with Session(engine) as session:
        session.execute(update(Post).where(Post.id == 1).values(status="deleted"))
        session.commit()

    body = client.get("/api/trends/tags").json()
    assert body["items"] == [
        {"name": "맛집", "post_count_24h": 1},
        {"name": "카페", "post_count_24h": 1},
    ]
    assert body["is_provisional"] is True and body["computed_at"].endswith("Z")


def test_trend_topics_are_empty_until_pipeline_ready(client):
    assert client.get("/api/trends/topics").json() == {"items": [], "computed_at": None}
    assert client.get("/api/trends/topics/1/posts").status_code == 404
