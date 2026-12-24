from tests.helpers import set_user


def test_post_directory(staff_client, other_client, engine):
    created = other_client.post("/api/posts", json={"title": "운영 확인", "content": "검토용 본문"})
    post_id = created.json()["id"]
    path = f"/api/admin/posts/{post_id}"
    assert staff_client.get(path).status_code == 403
    set_user(engine, "tester1", role="admin")
    results = staff_client.get("/api/admin/posts?q=확인&status=active").json()["items"]
    assert results[0]["id"] == post_id
    assert "content" not in results[0]
    assert staff_client.get(path).json()["content"] == "검토용 본문"
    assert other_client.delete(f"/api/posts/{post_id}").status_code == 204
    deleted = staff_client.get(path).json()
    assert deleted["status"] == "deleted" and deleted["content"] is None
    assert "운영 확인" not in str(deleted)
    assert staff_client.get("/api/admin/posts?q=확인").json()["items"] == []
    assert staff_client.get("/api/admin/posts/999").status_code == 404
