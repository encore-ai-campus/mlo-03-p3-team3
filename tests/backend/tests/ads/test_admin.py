"""광고 관리 (#234, 관리자 API §3)."""

import io
from datetime import timedelta
from types import SimpleNamespace

import pytest
from PIL import Image
from sqlalchemy.orm import Session

from tests.ads.test_serving import add_posts
from tests.helpers import set_user, signed_up
from tmi_admin.core.config import settings as admin_settings
from tmi_sns.core.config import settings
from tmi_sns.db.base import utcnow
from tmi_sns.modules.ads import serving
from tmi_sns.modules.ads.models import AdCampaign, AdClick, AdDailyDelivery

BASE = "/api/admin"


def iso(**delta) -> str:
    return (utcnow() + timedelta(**delta)).isoformat() + "Z"


def ok(response, status: int = 200) -> dict:
    assert response.status_code == status, response.text
    return response.json()


@pytest.fixture(autouse=True)
def ads_on(monkeypatch):
    monkeypatch.setattr(settings, "impression_signing_key", "k" * 32)
    serving.candidate_cache.clear()
    clock = SimpleNamespace(now=1.0)
    monkeypatch.setattr(serving, "time", SimpleNamespace(monotonic=lambda: clock.now))
    yield clock
    serving.candidate_cache.clear()


@pytest.fixture
def manager(staff_client, engine):
    set_user(engine, "tester1", role="ad_manager")
    return staff_client


@pytest.fixture
def operator(staff_other, engine):
    set_user(engine, "tester2", role="operator")
    return staff_other


@pytest.fixture
def brand(new_client, engine):
    api = signed_up(new_client(), "brand1")
    add_posts(engine, "brand1")
    return api


@pytest.fixture
def advertiser(manager, brand) -> int:
    body = {"name": "브랜드", "handle": "brand1"}
    return ok(manager.post(f"{BASE}/advertisers", json=body), 201)["id"]


def campaign_body(advertiser: int, **changes) -> dict:
    return {
        "advertiser_id": advertiser,
        "name": "겨울 공모전",
        "objective": "traffic",
        "bid_type": "cpm",
        "bid_amount": 1000,
        "daily_budget": 24_000,
        "total_budget": 100_000,
        "starts_at": iso(hours=-1),
        "ends_at": iso(days=3),
    } | changes


@pytest.fixture
def campaign(manager, advertiser) -> int:
    return ok(manager.post(f"{BASE}/ad-campaigns", json=campaign_body(advertiser)), 201)["id"]


@pytest.fixture
def group(manager, campaign) -> int:
    path = f"{BASE}/ad-campaigns/{campaign}/groups"
    return ok(manager.post(path, json={"placement": "feed"}), 201)["id"]


def add_creative(api, group: int, **changes) -> dict:
    body = {"headline": "겨울 공모전", "body": "참여해 보세요"} | changes
    return ok(api.post(f"{BASE}/ad-groups/{group}/creatives", json=body), 201)


def review(api, creative: dict, decision: str, note: str = ""):
    body = {"decision": decision, "review_version": creative["version"], "reason": note}
    return api.patch(f"{BASE}/ad-creatives/{creative['id']}/review", json=body)


def step(api, campaign: int, name: str):
    return api.post(f"{BASE}/ad-campaigns/{campaign}/{name}")


def shown(api) -> list[int]:
    return [slot["creative"]["id"] for slot in api.get("/api/feed?ads=true").json()["ads"]]


def test_register_review_and_run(manager, operator, client, campaign, group, ads_on):
    refused = step(manager, campaign, "submit")
    assert (refused.status_code, refused.json()["code"]) == (409, "NO_APPROVED_CREATIVE")
    creative = add_creative(manager, group)
    assert (creative["review_status"], creative["version"]) == ("pending", 1)
    assert step(manager, campaign, "submit").status_code == 409

    [waiting] = ok(operator.get(f"{BASE}/ad-creatives?review_status=pending"))["items"]
    assert waiting["id"] == creative["id"]
    assert ok(review(operator, creative, "approved"))["review_status"] == "approved"
    assert shown(client) == []
    assert ok(step(manager, campaign, "submit"))["status"] == "active"
    assert shown(client) == []
    ads_on.now += serving.CANDIDATE_TTL
    assert shown(client) == [creative["id"]]

    assert ok(step(manager, campaign, "pause"))["status"] == "paused"
    ads_on.now += serving.CANDIDATE_TTL
    assert shown(client) == []
    assert ok(step(manager, campaign, "resume"))["status"] == "active"
    ads_on.now += serving.CANDIDATE_TTL
    assert shown(client) == [creative["id"]]
    detail = ok(manager.get(f"{BASE}/ad-campaigns/{campaign}"))
    assert (detail["served"], detail["spend"]) == (2, 2)
    assert detail["groups"][0]["creatives"][0]["id"] == creative["id"]

    assert review(operator, creative, "suspended").status_code == 422
    ok(review(operator, creative, "suspended", "신고 확인"))
    ads_on.now += serving.CANDIDATE_TTL
    assert shown(client) == []
    ok(review(operator, creative, "approved"))
    assert ok(step(manager, campaign, "end"))["status"] == "ended"
    ads_on.now += serving.CANDIDATE_TTL
    assert shown(client) == []
    for name in ("submit", "pause", "resume", "end"):
        assert step(manager, campaign, name).status_code == 409


def test_edited_creative_needs_new_review(manager, operator, client, campaign, group, ads_on):
    creative = add_creative(manager, group)
    ok(review(operator, creative, "approved"))
    ok(step(manager, campaign, "submit"))
    path = f"{BASE}/ad-creatives/{creative['id']}"
    changed = ok(manager.patch(path, json={"headline": "바뀐 제목"}))
    assert (changed["review_status"], changed["version"]) == ("pending", 2)
    assert changed["reviewed_at"] is None
    assert shown(client) == []

    # 심사자가 이전 내용을 보고 있었다면 승인되지 않는다.
    assert review(operator, creative, "approved").status_code == 409
    ok(review(operator, changed, "rejected", "과장 표현"))
    assert review(operator, changed, "approved").status_code == 409
    again = ok(manager.patch(path, json={"body": "고친 문구"}))
    assert again["review_note"] is None
    ok(review(operator, again, "approved"))
    ads_on.now += serving.CANDIDATE_TTL
    assert shown(client) == [creative["id"]]


def test_roles_are_separated(
    manager, operator, admin_client, new_client, brand, engine, advertiser, staff_login
):
    signed_up(new_client(), "analyst1")
    analyst = staff_login("analyst1")
    brand_on_admin = staff_login("brand1")
    set_user(engine, "analyst1", role="analyst")
    body = campaign_body(advertiser)
    campaign = ok(manager.post(f"{BASE}/ad-campaigns", json=body), 201)["id"]
    group = ok(
        manager.post(f"{BASE}/ad-campaigns/{campaign}/groups", json={"placement": "feed"}), 201
    )["id"]
    creative = add_creative(manager, group)

    assert review(manager, creative, "approved").status_code == 403
    assert manager.get(f"{BASE}/ad-creatives").status_code == 403
    managing = [
        ("get", "/advertisers", None),
        ("post", "/advertisers", {"name": "a", "handle": "tester1"}),
        ("get", f"/advertisers/{advertiser}", None),
        ("patch", f"/advertisers/{advertiser}", {"name": "b"}),
        ("post", "/ad-campaigns", body),
        ("patch", f"/ad-campaigns/{campaign}", {"name": "b"}),
        ("post", f"/ad-campaigns/{campaign}/submit", {}),
        ("post", f"/ad-campaigns/{campaign}/groups", {"placement": "feed"}),
        ("patch", f"/ad-groups/{group}", {"status": "paused"}),
        ("post", f"/ad-groups/{group}/creatives", {"headline": "a", "body": "b"}),
        ("patch", f"/ad-creatives/{creative['id']}", {"body": "b"}),
    ]
    for api, status in (
        (operator, 403),
        (analyst, 403),
        (brand_on_admin, 403),
        (admin_client, 401),
    ):
        for method, path, payload in managing:
            extra = {} if payload is None else {"json": payload}
            response = getattr(api, method)(BASE + path, **extra)
            assert response.status_code == status, (path, response.text)
    for api, status in ((analyst, 403), (brand_on_admin, 403), (admin_client, 401)):
        assert review(api, creative, "approved").status_code == status
        assert api.get(f"{BASE}/ad-creatives").status_code == status
        # 캠페인 조회는 심사하는 운영자까지만 할 수 있다.
        for path in ("/ad-campaigns", f"/ad-campaigns/{campaign}"):
            assert api.get(BASE + path).status_code == status

    set_user(engine, "tester1", role="admin")
    ok(review(manager, creative, "approved"))
    assert ok(manager.get(f"{BASE}/advertisers"))["items"][0]["handle"] == "brand1"


def test_advertiser_rules(
    manager, client, operator, brand, advertiser, campaign, group, engine, ads_on
):
    for handle in ("nobody", "tester1"):
        response = manager.post(f"{BASE}/advertisers", json={"name": "a", "handle": handle})
        assert response.status_code == (422 if handle == "nobody" else 201)
    again = manager.post(f"{BASE}/advertisers", json={"name": "a", "handle": "brand1"})
    assert (again.status_code, again.json()["code"]) == (409, "ALREADY_ADVERTISER")

    ok(review(operator, add_creative(manager, group), "approved"))
    ok(step(manager, campaign, "submit"))
    assert len(shown(client)) == 1
    path = f"{BASE}/advertisers/{advertiser}"
    ok(manager.post(f"{path}/suspend", json={"reason": "정책 위반"}))
    ads_on.now += serving.CANDIDATE_TTL
    assert shown(client) == []
    body = campaign_body(advertiser)
    assert manager.post(f"{BASE}/ad-campaigns", json=body).status_code == 422
    listed = ok(manager.get(f"{BASE}/advertisers?status=suspended"))["items"]
    assert [row["id"] for row in listed] == [advertiser]


@pytest.mark.parametrize(
    "changes",
    [
        {"daily_budget": 200_000},
        {"bid_amount": 0},
        {"total_budget": 3_000_000_000},
        {"ends_at": iso(hours=-2)},
        {"starts_at": iso(days=4)},
        {"starts_at": "2026-12-23T00:00:00"},
        {"bid_type": "cpa"},
        {"name": "  "},
        {"advertiser_id": 999},
        {"age": 20},
    ],
)
def test_campaign_rejects_bad_values(manager, advertiser, changes):
    body = campaign_body(advertiser, **changes)
    assert manager.post(f"{BASE}/ad-campaigns", json=body).status_code == 422


def test_campaign_edit_keeps_budget_above_spend(manager, advertiser, campaign, engine):
    path = f"{BASE}/ad-campaigns/{campaign}"
    with Session(engine) as db:
        today = utcnow().date()
        db.add(AdDailyDelivery(campaign_id=campaign, delivery_date=today, hour=1, spend=500))
        db.commit()
    low = {"daily_budget": 100, "total_budget": 400}
    assert manager.patch(path, json=low).status_code == 422
    changed = ok(manager.patch(path, json=low | {"total_budget": 500, "reason": "예산 조정"}))
    assert (changed["total_budget"], changed["spend"]) == (500, 500)
    for bad in (
        {},
        {"reason": "이유만"},
        {"name": None},
        {"bid_type": "cpc"},
        {"status": "active"},
    ):
        assert manager.patch(path, json=bad).status_code == 422
    # 종료 시각이 지나면 고칠 수 없다.
    with Session(engine) as db:
        row = db.get(AdCampaign, campaign)
        row.status, row.ends_at = "active", utcnow() - timedelta(minutes=1)
        db.commit()
    assert ok(manager.get(path))["status"] == "ended"
    assert manager.patch(path, json={"name": "늦음"}).status_code == 409
    ended = ok(manager.get(f"{BASE}/ad-campaigns?status=ended"))["items"]
    assert [row["id"] for row in ended] == [campaign]
    assert ok(manager.get(f"{BASE}/ad-campaigns?status=active"))["items"] == []


def test_group_targets(manager, other_client, brand, campaign):
    post = {"title": "사진", "content": "본문", "tags": ["사진"]}
    assert other_client.post("/api/posts", json=post).status_code == 201
    path = f"{BASE}/ad-campaigns/{campaign}/groups"
    photo = {"type": "tag", "name": "#사진"}
    bad = [
        {"placement": "feed", "use_interest": True},
        {"placement": "feed", "targets": [photo]},
        {
            "placement": "feed",
            "use_interest": True,
            "targets": [{"type": "tag", "name": "없는태그"}],
        },
        {"placement": "search", "targets": [{"type": "keyword", "keyword_id": 999}]},
        {"placement": "feed", "targets": [{"type": "segment", "value": "heavy"}]},
        {"placement": "feed", "frequency_cap_daily": 0},
        {"placement": "feed", "age": 20},
    ]
    for body in bad:
        assert manager.post(path, json=body).status_code == 422, body
    body = {"placement": "feed", "use_interest": True, "targets": [photo, photo]}
    created = ok(manager.post(path, json=body), 201)
    assert created["targets"] == [{"type": "tag", "name": "사진"}]

    edit = f"{BASE}/ad-groups/{created['id']}"
    assert manager.patch(edit, json={"targets": []}).status_code == 422
    assert manager.patch(edit, json={"use_interest": False}).status_code == 422
    opened = ok(manager.patch(edit, json={"targets": [], "use_interest": False}))
    assert opened["targets"] == [] and opened["use_interest"] is False
    assert ok(manager.patch(edit, json={"status": "paused"}))["status"] == "paused"


def test_creative_landing_and_image(
    manager,
    operator,
    brand,
    group,
    client,
    monkeypatch,
    tmp_path,
    engine,
    campaign,
    auth_client,
    other_client,
):
    monkeypatch.setattr(settings, "media_root", str(tmp_path))
    monkeypatch.setattr(admin_settings, "media_root", str(tmp_path))

    def upload(api) -> dict:
        buffer = io.BytesIO()
        Image.new("RGB", (600, 400), (10, 90, 60)).save(buffer, "PNG")
        files = {"file": ("ad.png", buffer.getvalue(), "image/png")}
        return ok(api.post("/api/media", files=files), 201)

    mine = brand.get("/api/feed").json()["items"][0]["id"]
    foreign = ok(
        other_client.post("/api/posts", json={"title": "남의 글", "content": "본문"}), 201
    )["id"]
    path = f"{BASE}/ad-groups/{group}/creatives"
    text = {"headline": "제목", "body": "문구"}
    for bad in (
        {"landing_type": "post"},
        {"landing_type": "post", "landing_post_id": foreign},
        {"landing_type": "profile", "landing_post_id": mine},
        {"media_id": upload(other_client)["id"]},
        {"media_id": 999},
        {"headline": "가" * 41},
    ):
        assert manager.post(path, json=text | bad).status_code == 422, bad

    first, second = upload(auth_client), upload(auth_client)
    creative = add_creative(
        manager, group, media_id=first["id"], landing_type="post", landing_post_id=mine
    )
    assert creative["image_url"] == first["url"]
    # 이미 쓴 사진은 다른 소재나 게시물에 다시 쓸 수 없다.
    assert manager.post(path, json=text | {"media_id": first["id"]}).status_code == 422
    edit = f"{BASE}/ad-creatives/{creative['id']}"
    changed = ok(manager.patch(edit, json={"media_id": second["id"], "landing_type": "profile"}))
    assert changed["image_url"] == second["url"] and changed["landing_post_id"] is None
    assert not (tmp_path / first["url"].removeprefix("/media/")).exists()
    assert (tmp_path / second["url"].removeprefix("/media/")).exists()

    ok(review(operator, changed, "approved"))
    ok(step(manager, campaign, "submit"))
    [slot] = client.get("/api/feed?ads=true").json()["ads"]
    assert slot["creative"]["image_url"] == second["thumb_url"]


def test_reviewer_sees_detected_rules(manager, operator, group, engine, new_client, staff_login):
    signed_up(new_client(), "admin1")
    admin = staff_login("admin1")
    set_user(engine, "admin1", role="admin")
    rule = {
        "rule_code": "M02",
        "base_version": 0,
        "target": "post",
        "window_seconds": 60,
        "threshold": 1,
        "severity": "high",
        "active": True,
        "reason": "광고 금칙어",
        "terms": ["무조건 수익"],
    }
    ok(admin.post(f"{BASE}/policies", json=rule), 201)
    clean = add_creative(manager, group)
    assert clean["detected"] == []
    flagged = add_creative(manager, group, body="무조건 수익 보장")
    assert flagged["detected"] == [
        {"rule_code": "M02", "version": 1, "observed": 1, "severity": "high"}
    ]


def test_every_change_is_audited(manager, operator, advertiser, campaign, group, engine):
    creative = add_creative(manager, group)
    ok(review(operator, creative, "approved", "문제 없음"))
    ok(manager.patch(f"{BASE}/ad-campaigns/{campaign}", json={"bid_amount": 2000}))
    ok(step(manager, campaign, "submit"))
    set_user(engine, "tester1", role="admin")
    rows = ok(manager.get(f"{BASE}/audit?limit=50"))["items"]
    assert [(row["action"], row["target_type"], row["actor"]) for row in rows][::-1] == [
        ("ad.create", "advertiser", "tester1"),
        ("ad.create", "ad_campaign", "tester1"),
        ("ad.create", "ad_group", "tester1"),
        ("ad.create", "ad_creative", "tester1"),
        ("ad.review", "ad_creative", "tester2"),
        ("ad.update", "ad_campaign", "tester1"),
        ("ad.submit", "ad_campaign", "tester1"),
    ]
    [budget] = ok(manager.get(f"{BASE}/audit?target_type=ad_campaign&action=ad.update"))["items"]
    assert budget["before_state"]["bid_amount"] == 1000
    assert budget["after_state"]["bid_amount"] == 2000


ACCOUNT = {"email": "Cafe@Example.com", "handle": "new_cafe", "name": "새 카페"}


def test_admin_opens_an_advertiser_account_that_can_log_in(manager, new_client, engine):
    path = f"{BASE}/advertisers/accounts"
    assert manager.post(path, json=ACCOUNT).status_code == 403
    set_user(engine, "tester1", role="admin")
    made = ok(manager.post(path, json=ACCOUNT), 201)
    assert (made["handle"], made["name"], made["balance"]) == ("new_cafe", "새 카페", 0)
    assert len(made["temporary_password"]) >= 12

    login = {"email": "cafe@example.com", "password": made["temporary_password"]}
    member = new_client()
    ok(member.post("/api/auth/login", json=login))
    me = ok(member.get("/api/auth/me"))
    assert (me["nickname"], me["role"], me["is_advertiser"]) == ("새 카페", "member", True)

    # 비밀번호와 이메일은 감사 기록이나 이벤트에 남기지 않는다.
    with engine.connect() as db:
        for table in ("admin_audit_logs", "event_outbox"):
            rows = str(db.exec_driver_sql(f"SELECT * FROM {table}").all())
            assert made["temporary_password"] not in rows and "cafe@example.com" not in rows


def test_account_conflicts_leave_nothing_behind(manager, brand, engine):
    set_user(engine, "tester1", role="admin")
    path = f"{BASE}/advertisers/accounts"
    taken = manager.post(path, json=ACCOUNT | {"handle": "brand1"})
    assert (taken.status_code, taken.json()["code"]) == (409, "HANDLE_TAKEN")
    ok(manager.post(path, json=ACCOUNT), 201)
    again = manager.post(path, json=ACCOUNT | {"handle": "other_cafe"})
    assert (again.status_code, again.json()["code"]) == (409, "EMAIL_TAKEN")
    assert len(ok(manager.get(f"{BASE}/advertisers"))["items"]) == 1
    for wrong in ({"email": "x"}, {"handle": "한글"}, {"name": " "}, {"name": "가" * 31}):
        assert manager.post(path, json=ACCOUNT | wrong).status_code == 422


def test_campaign_list_pages_and_results(manager, operator, advertiser, campaign, group, engine):
    creative = add_creative(manager, group)["id"]
    body = campaign_body(advertiser, name="봄 할인")
    second = ok(manager.post(f"{BASE}/ad-campaigns", json=body), 201)["id"]
    with Session(engine) as db:
        db.add(
            AdDailyDelivery(
                campaign_id=campaign, delivery_date=utcnow().date(), hour=1, served=200, spend=300
            )
        )
        db.add_all(
            AdClick(
                impression_id=f"click-{n}",
                campaign_id=campaign,
                creative_id=creative,
                charged=0,
                clicked_at=utcnow(),
            )
            for n in range(3)
        )
        db.commit()

    first = ok(operator.get(f"{BASE}/ad-campaigns?limit=1&page=1"))
    last = ok(operator.get(f"{BASE}/ad-campaigns?limit=1&page=2"))
    assert [row["id"] for row in first["items"] + last["items"]] == [second, campaign]
    assert (first["total"], last["total"]) == (2, 2)
    assert (last["items"][0]["served"], last["items"][0]["clicks"]) == (200, 3)
    assert first["items"][0]["clicks"] == 0
    # 요약은 이 쪽만이 아니라 조건에 맞는 모든 캠페인의 합계다.
    assert first["summary"] == {
        "campaigns": 2,
        "served": 200,
        "clicks": 3,
        "spend": 300,
        "total_budget": 200_000,
    }
    empty = ok(operator.get(f"{BASE}/ad-campaigns?page=1&review_status=rejected"))
    assert (empty["total"], empty["summary"]["campaigns"], empty["summary"]["served"]) == (0, 0, 0)
    assert "total" not in ok(operator.get(f"{BASE}/ad-campaigns"))
    assert operator.get(f"{BASE}/ad-campaigns?page=0").status_code == 422
