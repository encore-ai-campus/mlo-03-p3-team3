from tests.helpers import set_user


def test_member_search_and_privacy(auth_client, other_client, engine):
    api = "/api/admin/users"
    assert auth_client.get(api).status_code == 403
    set_user(engine, "tester1", role="operator")
    page = auth_client.get(api + "?limit=1").json()
    assert len(page["items"]) == 1 and page["next_cursor"]
    next_page = auth_client.get(api, params={"cursor": page["next_cursor"]}).json()
    assert next_page["items"][0]["id"] != page["items"][0]["id"]
    result = auth_client.get(api + "?q=tester2&status=active").json()
    assert [item["handle"] for item in result["items"]] == ["tester2"]
    info = auth_client.get(api + "/tester2").json()
    assert "email" not in info and "password_hash" not in info
    assert auth_client.get(api + "/missing").status_code == 404
    assert auth_client.get(api + "?limit=0").status_code == 422
    set_user(engine, "tester1", role="analyst")
    assert auth_client.get(api + "/tester2").status_code == 403
