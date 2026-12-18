from tests.posts.test_reactions import create, set_post


def test_bookmark_is_idempotent_and_listed_newest_first(auth_client, other_client):
    first = create(other_client, title="첫 글")["id"]
    second = create(other_client, title="둘째 글")["id"]

    for post_id in (first, second, second):
        assert auth_client.put(f"/api/posts/{post_id}/bookmark").status_code == 204

    page = auth_client.get("/api/me/bookmarks").json()
    assert [item["id"] for item in page["items"]] == [second, first]
    assert all(item["bookmarked_by_me"] for item in page["items"])
    assert auth_client.get(f"/api/posts/{first}").json()["bookmarked_by_me"] is True
    # 북마크는 본인에게만 보인다.
    assert other_client.get("/api/me/bookmarks").json()["items"] == []
    assert other_client.get(f"/api/posts/{first}").json()["bookmarked_by_me"] is False

    assert auth_client.delete(f"/api/posts/{first}/bookmark").status_code == 204
    assert auth_client.delete(f"/api/posts/{first}/bookmark").status_code == 204
    assert [item["id"] for item in auth_client.get("/api/me/bookmarks").json()["items"]] == [second]


def test_bookmark_list_paginates(auth_client, other_client):
    ids = [create(other_client, title=f"글 {n}")["id"] for n in range(3)]
    for post_id in ids:
        auth_client.put(f"/api/posts/{post_id}/bookmark")

    page = auth_client.get("/api/me/bookmarks?limit=2").json()
    assert len(page["items"]) == 2 and page["next_cursor"]
    rest = auth_client.get(f"/api/me/bookmarks?limit=2&cursor={page['next_cursor']}").json()
    assert [item["id"] for item in rest["items"]] == [ids[0]]
    assert rest["next_cursor"] is None


def test_bookmarks_follow_post_state_and_blocks(engine, auth_client, other_client):
    deleted = create(other_client)["id"]
    hidden = create(other_client)["id"]
    kept = create(other_client)["id"]
    for post_id in (deleted, hidden, kept):
        auth_client.put(f"/api/posts/{post_id}/bookmark")

    other_client.delete(f"/api/posts/{deleted}")
    set_post(engine, hidden, status="hidden")
    assert [item["id"] for item in auth_client.get("/api/me/bookmarks").json()["items"]] == [kept]

    auth_client.put("/api/users/tester2/block")
    assert auth_client.get("/api/me/bookmarks").json()["items"] == []
    assert auth_client.put(f"/api/posts/{kept}/bookmark").status_code == 404


def test_bookmark_requires_login_and_visible_post(client, auth_client):
    assert client.put("/api/posts/1/bookmark").status_code == 401
    assert client.get("/api/me/bookmarks").status_code == 401
    assert auth_client.put("/api/posts/999/bookmark").status_code == 404
