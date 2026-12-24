from sqlalchemy import update
from sqlalchemy.orm import Session

from tmi_sns.modules.posts.models import Post


def create(client, title="제목") -> int:
    response = client.post("/api/posts", json={"title": title, "content": "본문"})
    assert response.status_code == 201
    return response.json()["id"]


def ids(response) -> list[int]:
    return [item["id"] for item in response.json()["items"]]


def test_user_posts_show_active_posts(auth_client, client):
    first = create(auth_client)
    second = create(auth_client)
    gone = create(auth_client)
    auth_client.delete(f"/api/posts/{gone}")

    assert ids(client.get("/api/users/tester1/posts")) == [second, first]


def test_author_also_sees_own_hidden_posts(auth_client, other_client, engine):
    visible = create(auth_client)
    hidden = create(auth_client)
    with Session(engine) as session:
        session.execute(update(Post).where(Post.id == hidden).values(status="hidden"))
        session.commit()

    mine = auth_client.get("/api/users/tester1/posts").json()["items"]
    assert [(p["id"], p["status"]) for p in mine] == [(hidden, "hidden"), (visible, "active")]
    assert ids(other_client.get("/api/users/tester1/posts")) == [visible]


def test_user_posts_respect_blocks(auth_client, other_client):
    create(other_client)
    auth_client.put("/api/users/tester2/block")

    # 내가 차단한 사람: 빈 목록, 나를 차단한 사람: 404
    assert auth_client.get("/api/users/tester2/posts").json()["items"] == []
    assert other_client.get("/api/users/tester1/posts").status_code == 404


def test_user_posts_of_missing_user_is_404(client):
    assert client.get("/api/users/nobody/posts").status_code == 404
