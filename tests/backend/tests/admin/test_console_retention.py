from tests.helpers import set_user

URL = "/api/admin/retention"
PARAMS = {"from": "2026-12-01T15:00:00Z", "to": "2026-12-20T15:00:00Z", "granularity": "day"}


def test_retention(staff_client, engine):
    assert staff_client.get(URL, params=PARAMS).status_code == 403
    set_user(engine, "tester1", role="admin")
    assert staff_client.get(URL, params={**PARAMS, "to": PARAMS["from"]}).status_code == 422
    data = staff_client.get(URL, params=PARAMS).json()
    assert data["cohorts"] == [] and data["funnel"] == [None] * 4
    from tmi_admin.modules.analytics.retention import cohort_table

    r = dict(cohort_date="2026-12-02", day_n=1, cohort_size=20, retained=7, is_final=1)
    days = cohort_table([r, {**r, "day_n": 7, "is_final": 0}])[0]["days"]
    assert days[1]["rate"] == 35 and days[7]["rate"] is None and days[7]["retained"] is None


def test_csv(staff_client, engine):
    url = "/api/admin/stats/{}/export"
    set_user(engine, "tester1", role="operator")
    assert staff_client.get(url.format("joins"), params=PARAMS).status_code == 403
    set_user(engine, "tester1", role="analyst")
    for key in ["joins", "posts", "comments", "retention", "traffic", "search"]:
        res = staff_client.get(url.format(key), params=PARAMS)
        assert res.status_code == 200 and res.content.startswith(b"\xef\xbb\xbf")
        assert "tester1" not in res.text and "@" not in res.text
        assert res.headers["cache-control"] == "no-store"
    assert staff_client.get(url.format("users"), params=PARAMS).status_code == 422
