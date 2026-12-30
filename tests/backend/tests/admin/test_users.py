import pytest

from tests.helpers import set_user


def test_member_search_and_privacy(staff_client, staff_other, engine):
    api = "/api/admin/users"
    assert staff_client.get(api).status_code == 403
    set_user(engine, "tester1", role="operator")
    page = staff_client.get(api + "?limit=1").json()
    assert len(page["items"]) == 1 and page["next_cursor"]
    next_page = staff_client.get(api, params={"cursor": page["next_cursor"]}).json()
    assert next_page["items"][0]["id"] != page["items"][0]["id"]
    result = staff_client.get(api + "?q=tester2&status=active").json()
    assert [item["handle"] for item in result["items"]] == ["tester2"]
    info = staff_client.get(api + "/tester2").json()
    assert "email" not in info and "password_hash" not in info
    assert staff_client.get(api + "/missing").status_code == 404
    assert staff_client.get(api + "?limit=0").status_code == 422
    set_user(engine, "tester1", role="analyst")
    assert staff_client.get(api + "/tester2").status_code == 403


@pytest.mark.parametrize(
    "path",
    [
        "users",
        "posts",
        "audit",
        "reports",
        "appeals",
        "incidents",
        "search-keywords",
        "advertisers",
        "ad-campaigns",
        "ad-creatives",
    ],
)
def test_every_list_reports_total_for_page_numbers(staff_client, engine, path):
    set_user(engine, "tester1", role="admin")
    result = staff_client.get(f"/api/admin/{path}?page=1&limit=1")
    assert result.status_code == 200, result.text
    assert result.json()["total"] >= len(result.json()["items"])
    beyond = staff_client.get(f"/api/admin/{path}?page=999&limit=1").json()
    assert beyond["items"] == [] and beyond["total"] == result.json()["total"]


def test_member_page_numbers(staff_client, staff_other, engine):
    set_user(engine, "tester1", role="operator")
    pages = [staff_client.get(f"/api/admin/users?limit=1&page={n}").json() for n in (1, 2)]
    assert pages[0]["total"] == 2
    assert {row["handle"] for part in pages for row in part["items"]} == {"tester1", "tester2"}
