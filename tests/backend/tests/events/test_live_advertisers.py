"""가상 회사가 광고에 사진을 붙여 다시 내는 부분(advertisers.py)을 실제 앱에 붙여 확인한다."""

import importlib
import json  # noqa: I001  # 아래 순서대로 불러야 simulation/live가 경로에 들어간다
from urllib.parse import parse_qs, urlsplit

import pytest
from PIL import Image

from tests.ads.test_admin import BASE, ads_on, brand, manager, ok, operator  # noqa: F401
from tests.events.test_live_simulator import CONFIG
from tests.helpers import PASSWORD
from tmi_advertiser.core.config import settings as advertiser_settings

# 위의 test_live_simulator가 simulation/live를 경로에 넣는다.
advertisers = importlib.import_module("advertisers")


@pytest.fixture
def company(advertiser_client, brand, manager, tmp_path, monkeypatch):  # noqa: F811
    """brand1을 가상 회사로 쓴다. 보낸 요청의 이름은 company.calls에 남는다."""
    ok(manager.post(f"{BASE}/advertisers", json={"handle": "brand1", "name": "온결니트"}), 201)
    login = {"email": "brand1@example.com", "password": PASSWORD}
    ok(advertiser_client.post("/api/auth/login", json=login))
    calls = []

    class Site:
        def call(self, name, method, path, body=None):
            calls.append(name)
            kind = (
                {"content": body[1], "headers": {"Content-Type": body[0]}}
                if isinstance(body, tuple)
                else {"json": body}
            )
            answer = advertiser_client.request(method, path, **kind)
            return answer.status_code, answer.json()

    monkeypatch.setattr(advertiser_settings, "media_root", str(tmp_path))
    monkeypatch.setattr(advertisers, "FOLDER", tmp_path)
    monkeypatch.setattr(advertisers, "IMAGES", tmp_path)
    row = json.loads((advertisers.ROOT / "advertisers.json").read_text("utf-8"))[0]
    made = advertisers.Company(row | {"handle": "brand1"}, CONFIG, PASSWORD)
    made.ads, made.calls = Site(), calls
    return made


def draw(folder) -> None:
    for n, color in enumerate(("red", "green", "blue"), 1):
        Image.new("RGB", (64, 64), color).save(folder / f"brand1_{n}.png")


def test_ready_pictures_go_in_the_first_review(company, advertiser_client, tmp_path):
    """사진이 먼저 준비돼 있으면 붙여서 한 번만 심사에 낸다."""
    draw(tmp_path)
    assert "사진 3장" in company.advertise()
    path = f"/api/advertiser/ad-groups/{company.done['group']}/creatives"
    made = ok(advertiser_client.get(path))["items"]
    assert len(made) == 3
    assert all(c["image_url"] and c["review_status"] == "PENDING" for c in made)
    assert company.calls.count("submit") == 1
    before = len(company.calls)
    company.advertise()
    assert len(company.calls) == before


def test_pictures_go_on_after_the_ad_is_returned(company, advertiser_client, operator, tmp_path):  # noqa: F811
    """반려된 광고에 사진을 붙여 다시 낸다. 중간에 끊겨도 이미 올린 사진은 다시 올리지 않는다."""
    calls, row = company.calls, company.row
    company.advertise()
    assert "그대로" in company.picture()

    def creatives():
        path = f"/api/advertiser/ad-groups/{company.done['group']}/creatives"
        return ok(advertiser_client.get(path))["items"]

    judged = {"decision": "rejected", "review_version": 1, "reason": "이미지 추가 후 재신청"}
    judged["review_version"] = creatives()[0]["review_version"]
    path = f"{BASE}/ad-creatives/{company.done['creative']}/review"
    ok(operator.patch(path, json=judged))
    draw(tmp_path)

    real, company.creative = company.creative, None
    with pytest.raises(TypeError):  # 두 번째 사진에서 끊긴 것처럼
        company.picture()
    company.creative = real
    assert "사진 3장" in company.picture()
    made = creatives()
    assert len(made) == 3 and {c["headline"] for c in made} == {row["ad"]["headline"]}
    assert all(c["image_url"] and c["review_status"] == "PENDING" for c in made)
    before = len(calls)
    company.picture()  # 다시 불러도 하는 일이 없다
    assert len(calls) == before

    # 승인된 뒤 주소를 바꾸면 캠페인은 그대로이고 소재만 다시 심사받는다.
    assert len(made) == 3
    for item in made:
        url = urlsplit(item["landing_url"])
        assert (url.scheme, url.netloc, url.path) == ("https", "search.naver.com", "/search.naver")
        assert parse_qs(url.query) == {"query": ["겨울 니트"]}
    for c in made:
        judged = {"decision": "APPROVED", "reason": "확인", "review_version": c["review_version"]}
        ok(operator.patch(f"{BASE}/ad-creatives/{c['creative_id']}/review", json=judged))
    campaign = f"/ad-campaigns/{company.done['campaign']}"
    ok(operator.patch(f"{BASE}{campaign}/review", json={"decision": "APPROVED", "reason": "확인"}))
    company.row["field"] = "니트 & 코트"
    company.relink()
    moved = sorted(creatives(), key=lambda c: c["creative_id"])
    assert len(moved) == 3
    for item in moved:
        assert parse_qs(urlsplit(item["landing_url"]).query) == {"query": ["니트 & 코트"]}
    assert {c["review_status"] for c in moved} == {"PENDING"}
    path = f"/api/advertiser/campaigns/{company.done['campaign']}"
    assert ok(advertiser_client.get(path))["review_status"] == "APPROVED"
    before = len(calls)
    company.relink()
    assert len(calls) == before
