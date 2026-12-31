import json

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, update
from sqlalchemy.orm import Session
from sqlalchemy.pool import QueuePool

from tests.helpers import ONE_DB, signed_up
from tmi_sns.common.outbox import ACTIVITY_ENVELOPE
from tmi_sns.common.ratelimit import limiter
from tmi_sns.core.config import settings
from tmi_sns.core.errors import AppError
from tmi_sns.db.base import Base
from tmi_sns.db.session import get_db
from tmi_sns.main import app
from tmi_sns.modules.accounts.models import User
from tmi_sns.modules.events.models import EventOutbox
from tmi_sns.modules.posts.models import Hashtag, Post
from tmi_sns.modules.search import service
from tmi_sns.modules.search.models import SearchKeyword
from tmi_sns.modules.search.service import normalize_query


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


def search_events(caplog) -> list[dict]:
    lines = [r.getMessage() for r in caplog.records if r.name == "app.events"]
    return [json.loads(line) for line in lines]


def test_search_records_keyword_without_raw_query(client, engine, caplog):
    client.get("/api/search", params={"q": "  Secret  Term "})
    client.get("/api/search", params={"q": "secret term"})

    with Session(engine) as session:
        keywords = session.scalars(select(SearchKeyword)).all()
        assert [k.normalized for k in keywords] == ["secret term"]
        assert keywords[0].review_status == "pending"
        # 업무 데이터를 바꾸지 않는 이벤트라 outbox에는 쓰지 않는다(#147).
        assert session.scalars(select(EventOutbox)).all() == []
        keyword_id = keywords[0].id
    events = search_events(caplog)
    assert [e["event_type"] for e in events] == ["search.completed", "search.served"] * 2
    assert set(events[0]["payload"]) == {
        "user_id",
        "search_id",
        "keyword_id",
        "scope",
        "result_count",
        "latency_ms",
    }
    assert events[0]["payload"]["keyword_id"] == keyword_id
    assert events[0]["payload"]["user_id"] is None  # 로그인하지 않은 검색
    assert "secret" not in caplog.text.lower()


def test_search_works_when_recording_fails(auth_client, client, monkeypatch, caplog):
    create(auth_client, title="점심")

    def fail(*args):
        raise RuntimeError("점심")

    monkeypatch.setattr(service, "_keyword_id", fail)
    response = client.get("/api/search", params={"q": "점심", "scope": "posts"})
    assert response.status_code == 200 and len(response.json()["items"]) == 1
    assert "search record failed: RuntimeError" in caplog.text and "점심" not in caplog.text


def test_cdc_search_commits_before_success_and_retries_on_failure(client, engine, monkeypatch):
    monkeypatch.setattr(settings, "activity_outbox_enabled", True)
    assert client.get("/api/search", params={"q": "합성 검색"}).status_code == 200
    with Session(engine) as db:
        rows = db.scalars(select(EventOutbox).order_by(EventOutbox.id)).all()
        assert [row.payload[ACTIVITY_ENVELOPE]["event_type"] for row in rows] == [
            "search.completed",
            "search.served",
        ]
        assert all("합성 검색" not in str(row.payload) for row in rows)

    def unavailable(*_):
        raise RuntimeError()

    monkeypatch.setattr(service, "_keyword_id", unavailable)
    assert client.get("/api/search", params={"q": "실패"}).status_code == 503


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


def test_trend_tags_hide_rejected_and_deleted(auth_client, client, engine, monkeypatch):
    monkeypatch.setattr(service, "TREND_TAG_AUTHORS", 1)
    create(auth_client, tags=["맛집"])
    create(auth_client, tags=["맛집", "카페"])
    create(auth_client, tags=["비밀"])
    approve_tags(engine, "맛집")  # 카페는 심사 전이다
    with Session(engine) as session:
        session.execute(
            update(Hashtag).where(Hashtag.name == "비밀").values(review_status="rejected")
        )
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


# ---- 개수·이어 보기·인기순 (#142·#156·#158) ----


def add_posts(engine, n: int, **values) -> list[int]:
    with Session(engine) as session:
        rows = [Post(author_id=1, title=f"점심 {i}", content="본문", **values) for i in range(n)]
        session.add_all(rows)
        session.commit()
        return [row.id for row in rows]


def search(client, **params) -> dict:
    response = client.get("/api/search", params={"q": "점심", **params})
    assert response.status_code == 200, response.text
    return response.json()


def test_counts_only_requested_scope_and_first_page(auth_client, client, engine):
    add_posts(engine, 30)

    first = search(client, scope="posts")
    second = search(client, scope="posts", cursor=first["next_cursor"])

    assert first["counts"] == {"posts": 30, "users": None, "tags": None}
    assert second["counts"] == {"posts": None, "users": None, "tags": None}
    assert len(second["items"]) == 10 and second["next_cursor"] is None


@pytest.mark.parametrize(("n", "capped"), [(100, []), (101, ["posts"])])
def test_count_stops_at_cap(auth_client, client, engine, n, capped):
    add_posts(engine, n)
    body = search(client)
    assert body["counts"]["posts"] == 100 and body["counts_capped"] == capped
    assert len(body["sections"]["posts"]) == 5


def test_scrolling_is_not_recorded_as_new_search(auth_client, client, engine, caplog):
    add_posts(engine, 30)
    first = search(client, scope="posts")
    second = search(client, scope="posts", cursor=first["next_cursor"])
    events = search_events(caplog)
    assert [e["event_type"] for e in events] == [
        "search.completed",
        "search.served",
        "search.served",
    ]
    assert events[-1]["payload"]["search_id"] == second["search_id"] != first["search_id"]
    assert events[-1]["payload"]["rank_basis"] == "page"


def test_mention_suggestions_are_not_recorded_or_counted_as_search(auth_client, engine, caplog):
    """@ 자동 완성(#196)은 검색 통계에 남지 않고, 검색 횟수 제한도 쓰지 않는다."""
    for _ in range(60):
        body = search(auth_client, q="tester", scope="users", suggest=True)
    assert [u["handle"] for u in body["items"]] == ["tester1"]
    assert search_events(caplog) == []
    with Session(engine) as session:
        assert session.scalars(select(SearchKeyword)).all() == []

    params = {"q": "tester", "scope": "users", "suggest": True}
    assert auth_client.get("/api/search", params=params).status_code == 429
    search(auth_client, q="tester", scope="users")
    assert [e["event_type"] for e in search_events(caplog)] == ["search.completed", "search.served"]


def test_user_results_continue_with_cursor(new_client, client):
    for i in range(3):
        signed_up(new_client(), f"lunch{i}")
    first = search(client, q="lunch", scope="users", limit=2)
    second = search(client, q="lunch", scope="users", limit=2, cursor=first["next_cursor"])
    assert [u["handle"] for u in first["items"] + second["items"]] == ["lunch2", "lunch1", "lunch0"]


def test_popular_sort_orders_by_reactions_and_keeps_pages_stable(auth_client, client, engine):
    plain = add_posts(engine, 3)
    liked = add_posts(engine, 1, like_count=50)
    add_posts(engine, 2)

    first = search(client, scope="posts", sort="popular", limit=2)
    with Session(engine) as session:
        session.execute(update(Post).where(Post.id == plain[0]).values(like_count=9999))
        session.commit()
    ids = [p["id"] for p in first["items"]]
    cursor = first["next_cursor"]
    while cursor:
        page = search(client, scope="posts", sort="popular", limit=2, cursor=cursor)
        ids += [p["id"] for p in page["items"]]
        cursor = page["next_cursor"]

    assert ids[0] == liked[0] and len(ids) == len(set(ids)) == 6
    assert search(client, scope="posts")["items"][0]["id"] != liked[0]


def test_search_sql_has_no_lower_call():
    from sqlalchemy.dialects import mysql

    for stmt in (service._posts_stmt(None, set(), "a"), service._users_stmt(set(), "a")):
        assert "lower(" not in str(stmt.compile(dialect=mysql.dialect()))


def test_user_matching_both_conditions_appears_once(new_client, client, engine):
    signed_up(new_client(), "lunch_a")
    signed_up(new_client(), "gone")
    with Session(engine) as session:
        for user in session.scalars(select(User)):
            user.profile.nickname = f"Lunch {user.handle}"
            if user.handle == "gone":
                user.status = "withdrawn"
        session.commit()

    body = search(client, q="lunch", scope="users")
    assert [u["handle"] for u in body["items"]] == ["lunch_a"] and body["counts"]["users"] == 1


def test_record_does_not_hold_second_connection(tmp_path, monkeypatch):
    """응답 뒤 검색 기록을 남길 때 요청의 DB 연결을 먼저 돌려준다.

    함께 쥐고 있으면 동시 검색이 연결 풀을 채운 순간 서로 기다리며 멈춘다.
    """
    pool = create_engine(
        f"sqlite:///{tmp_path / 'pool.db'}",
        execution_options=ONE_DB,
        poolclass=QueuePool,
        pool_size=1,
        max_overflow=0,
        pool_timeout=0.5,
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(pool)

    def one_connection_db():
        with Session(pool) as session:
            yield session

    monkeypatch.setitem(app.dependency_overrides, get_db, one_connection_db)
    monkeypatch.setattr(settings, "cookie_secure", False)
    limiter.reset()
    try:
        with TestClient(app) as api:
            signed_up(api, "tester1")
            assert api.get("/api/search", params={"q": "고양이"}).status_code == 200
        with Session(pool) as db:
            assert db.scalar(select(SearchKeyword.normalized)) == "고양이"
    finally:
        limiter.reset()
        pool.dispose()
