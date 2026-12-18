import pytest
from sqlalchemy.orm import Session

from app.modules.posts import router as posts_router
from app.modules.posts.models import Post


@pytest.fixture(autouse=True)
def enable_post_update(monkeypatch):
    monkeypatch.setattr(posts_router, "POST_UPDATE_TEST_ENABLED", True)


def test_update_saves_only_submitted_fields(posts_api):
    client, engine = posts_api
    created = client.post("/api/posts1", json={"title": "처음 제목", "content": "처음 본문"})
    assert created.status_code == 201
    post_id = created.json()["id"]

    response = client.patch(f"/api/posts1/{post_id}", json={"title": "  수정한 제목  "})
    assert response.status_code == 200
    assert response.json() == {"id": post_id, "title": "수정한 제목", "content": "처음 본문"}

    response = client.patch(f"/api/posts1/{post_id}", json={"content": "수정한 본문"})
    assert response.status_code == 200
    with Session(engine) as session:
        post = session.get(Post, post_id)
        assert post is not None
        assert (post.title, post.content) == ("수정한 제목", "수정한 본문")


def test_update_returns_not_found_for_missing_post(posts_api):
    client, _ = posts_api
    response = client.patch("/api/posts1/999", json={"title": "새 제목"})
    assert response.status_code == 404
    assert response.json() == {"detail": "게시글을 찾을 수 없습니다."}


@pytest.mark.parametrize("payload", [{}, {"title": "  "}, {"content": None}, {"id": 1}])
def test_update_rejects_invalid_payload(posts_api, payload):
    client, _ = posts_api
    response = client.patch("/api/posts1/1", json=payload)
    assert response.status_code == 422


def test_update_requires_test_flag(posts_api, monkeypatch):
    client, _ = posts_api
    monkeypatch.setattr(posts_router, "POST_UPDATE_TEST_ENABLED", False)
    response = client.patch("/api/posts1/1", json={"title": "새 제목"})
    assert response.status_code == 404
    assert response.json() == {"detail": "게시글 수정 테스트가 비활성화되어 있습니다."}
