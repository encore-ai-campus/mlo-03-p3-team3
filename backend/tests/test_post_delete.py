import pytest
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.main import app
from app.modules.posts import router as posts_router
from app.modules.posts.models import Post


@pytest.fixture(autouse=True)
def enable_post_delete(monkeypatch):
    monkeypatch.setattr(posts_router, "POST_DELETE_TEST_ENABLED", True)


def create_test_post(client):
    response = client.post("/api/posts1", json={"title": "테스트 제목", "content": "테스트 본문"})
    assert response.status_code == 201
    return response.json()["id"]


def test_delete_removes_only_requested_post(posts_api):
    client, engine = posts_api
    other_id = create_test_post(client)
    post_id = create_test_post(client)

    response = client.delete(f"/api/posts1/{post_id}")

    assert response.status_code == 204
    assert response.content == b""
    with Session(engine) as session:
        assert session.get(Post, post_id) is None
        assert session.get(Post, other_id) is not None


def test_delete_returns_not_found_for_already_deleted_post(posts_api):
    client, _ = posts_api
    post_id = create_test_post(client)
    assert client.delete(f"/api/posts1/{post_id}").status_code == 204

    response = client.delete(f"/api/posts1/{post_id}")

    assert response.status_code == 404
    assert response.json() == {"detail": "게시글을 찾을 수 없습니다."}


def test_delete_preserves_post_when_disabled(posts_api, monkeypatch):
    client, engine = posts_api
    post_id = create_test_post(client)
    monkeypatch.setattr(posts_router, "POST_DELETE_TEST_ENABLED", False)

    response = client.delete(f"/api/posts1/{post_id}")

    assert response.status_code == 404
    with Session(engine) as session:
        assert session.get(Post, post_id) is not None


def test_delete_returns_unavailable_without_database(posts_api, monkeypatch):
    client, _ = posts_api
    monkeypatch.setitem(app.dependency_overrides, get_db, lambda: None)

    response = client.delete("/api/posts1/1")

    assert response.status_code == 503


def test_delete_preserves_post_on_database_error(posts_api):
    client, engine = posts_api
    post_id = create_test_post(client)
    with engine.connect() as connection:
        connection.exec_driver_sql("PRAGMA query_only = ON")

    response = client.delete(f"/api/posts1/{post_id}")

    assert response.status_code == 503
    with Session(engine) as session:
        assert session.get(Post, post_id) is not None
