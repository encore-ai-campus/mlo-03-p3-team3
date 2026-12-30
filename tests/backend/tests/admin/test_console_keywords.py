from tests.helpers import set_user

URL = "/api/admin/keywords"
PARAMS = {"from": "2026-12-01T15:00:00Z", "to": "2026-12-20T15:00:00Z", "granularity": "day"}


def test_keywords(staff_client, engine):
    assert staff_client.get(URL, params=PARAMS).status_code == 403
    set_user(engine, "tester1", role="admin")
    assert staff_client.get(URL, params={**PARAMS, "to": PARAMS["from"]}).status_code == 422
    data = staff_client.get(URL, params=PARAMS).json()
    assert data == {
        "items": [],
        "available": False,
        "quality_checks": "unchecked",
        "quality_warning": None,
    }
    from tmi_admin.modules.analytics.keywords import rank

    row = dict(id=1, word="축구", volume=16, peak=5, empty=8, clicks=4)
    assert not rank([{**row, "peak": 4}], [])
    assert rank([row], [])[0]["before"] is None
    item = rank([row], [dict(id=1, volume=10, peak=5)])[0]
    assert item["rising"] and item["zero_rate"] == 50
