from tests.helpers import signed_up


def create(client, title="제목") -> int:
    response = client.post("/api/posts", json={"title": title, "content": "본문"})
    assert response.status_code == 201
    return response.json()["id"]


def ids(page: dict) -> list[int]:
    return [item["id"] for item in page["items"]]


def test_latest_feed_is_public_and_marks_likes(auth_client, other_client, client):
    first = create(auth_client)
    second = create(other_client)
    other_client.put(f"/api/posts/{first}/like")

    assert ids(client.get("/api/feed").json()) == [second, first]
    page = other_client.get("/api/feed", params={"tab": "latest"}).json()
    liked = {item["id"]: item["liked_by_me"] for item in page["items"]}
    assert liked == {first: True, second: False}


def test_following_feed_shows_followees_and_me(auth_client, other_client, new_client):
    third = signed_up(new_client(), "tester3")
    mine = create(auth_client)
    followed = create(other_client)
    create(third)
    auth_client.put("/api/users/tester2/follow")

    assert ids(auth_client.get("/api/feed", params={"tab": "following"}).json()) == [
        followed,
        mine,
    ]


def test_following_feed_requires_login(client):
    response = client.get("/api/feed", params={"tab": "following"})
    assert response.status_code == 401


def test_feed_rejects_unknown_tab(client):
    assert client.get("/api/feed", params={"tab": "popular"}).status_code == 422


def test_feed_hides_blocked_authors(auth_client, other_client):
    create(other_client)
    auth_client.put("/api/users/tester2/block")
    assert auth_client.get("/api/feed").json()["items"] == []


def test_new_count(auth_client, other_client, client):
    since = create(auth_client)
    create(other_client)
    create(auth_client)

    assert client.get("/api/feed/new-count", params={"since_id": since}).json() == {"count": 2}
    following = auth_client.get(
        "/api/feed/new-count", params={"since_id": since, "tab": "following"}
    ).json()
    assert following == {"count": 1}
    assert client.get("/api/feed/new-count").status_code == 422
