"""광고주가 직접 광고를 만들고 심사를 받아 클릭 비용을 내는 전체 흐름 (P0, #221)."""

import csv
import io
from datetime import datetime, timedelta
from uuid import uuid4

import pytest
from PIL import Image
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from tests.ads.test_admin import (  # noqa: F401
    BASE,
    ads_on,
    advertiser,
    brand,
    iso,
    manager,
    ok,
    operator,
)
from tests.ads.test_clicks import click
from tests.helpers import PASSWORD, set_user, signed_up
from tmi_advertiser.core.config import settings as advertiser_settings
from tmi_sns.db.base import utcnow
from tmi_sns.modules.accounts.models import User
from tmi_sns.modules.ads import serving
from tmi_sns.modules.ads.models import (
    AdAccount,
    AdCampaign,
    AdClick,
    AdDailyDelivery,
    AdInterest,
    AdInterestHashtag,
    AdPolicy,
    AdTransaction,
)
from tmi_sns.modules.posts.models import Hashtag, MediaAsset, Post, PostHashtag, PostLike

SITE = "/api/advertiser"
LINK = "https://example.com/winter"


@pytest.fixture
def site(advertiser, advertiser_client):  # noqa: F811
    login = {"email": "brand1@example.com", "password": PASSWORD}
    ok(advertiser_client.post("/api/auth/login", json=login))
    return advertiser_client


@pytest.fixture
def boss(manager, engine):  # noqa: F811
    """크레딧을 지급할 수 있는 관리자."""
    set_user(engine, "tester1", role="admin")
    return manager


def draft(**changes) -> dict:
    return {
        "name": "겨울 신상품",
        "objective": "TRAFFIC",
        "starts_at": iso(hours=-1),
        "ends_at": iso(days=7),
        "total_budget": 100_000,
        "daily_budget": 24_000,
    } | changes


def group_body(**changes) -> dict:
    return {
        "name": "모든 회원",
        "targeting": {"interest_ids": [], "placements": ["FEED"]},
        "enabled": True,
    } | changes


def copy(**changes) -> dict:
    text = {"name": "소재 A", "headline": "겨울 옷", "body": "신상품"}
    return text | {"landing_url": LINK} | changes


@pytest.fixture
def made(site) -> tuple[int, int, int]:
    campaign = ok(site.post(f"{SITE}/campaigns", json=draft()), 201)["campaign_id"]
    group = ok(site.post(f"{SITE}/campaigns/{campaign}/groups", json=group_body()), 201)
    creative = ok(site.post(f"{SITE}/ad-groups/{group['group_id']}/creatives", json=copy()), 201)
    return campaign, group["group_id"], creative["creative_id"]


def approve_creative(api, creative: int, version: int = 1):
    body = {"decision": "APPROVED", "review_version": version, "reason": "확인"}
    return api.patch(f"{BASE}/ad-creatives/{creative}/review", json=body)


def approve_campaign(api, campaign: int):
    body = {"decision": "APPROVED", "reason": "확인"}
    return api.patch(f"{BASE}/ad-campaigns/{campaign}/review", json=body)


def credit(api, advertiser: int, amount: int = 10_000, key: str | None = None):  # noqa: F811
    body = {
        "advertiser_id": advertiser,
        "type": "VIRTUAL_CREDIT",
        "amount": amount,
        "reason": "시험용",
    }
    headers = {"Idempotency-Key": key or str(uuid4())}
    return api.post(f"{BASE}/ads/billing/adjustments", json=body, headers=headers)


@pytest.fixture
def live(site, operator, boss, advertiser, made):  # noqa: F811
    """심사를 통과하고 잔액이 있어 지금 나가는 광고."""
    campaign, _, creative = made
    ok(site.post(f"{SITE}/campaigns/{campaign}/submit"))
    ok(approve_creative(operator, creative))
    ok(approve_campaign(operator, campaign))
    ok(credit(boss, advertiser), 201)
    return made


def shown(api) -> list[dict]:
    serving.candidate_cache.clear()
    return api.get("/api/feed?ads=true").json()["ads"]


def why(api, slots: list[dict]) -> list[str]:
    asked = [api.get("/api/ads/why", params={"token": row["impression_token"]}) for row in slots]
    return [ok(answer)["reason"] for answer in asked]


def state(site, campaign: int) -> tuple[str, str, str]:
    data = ok(site.get(f"{SITE}/campaigns/{campaign}"))
    return data["review_status"], data["delivery_status"], data["state"]


# ---- 만들기와 심사 ----


def test_ad_runs_only_after_both_reviews_and_credit(
    site,
    operator,  # noqa: F811
    boss,
    advertiser,  # noqa: F811
    client,
    made,
):
    campaign, _, creative = made
    assert state(site, campaign) == ("DRAFT", "NOT_STARTED", "preparing")
    sent = ok(site.post(f"{SITE}/campaigns/{campaign}/submit"))
    assert (sent["review_status"], sent["delivery_status"]) == ("PENDING", "NOT_STARTED")
    assert site.post(f"{SITE}/campaigns/{campaign}/submit").status_code == 409

    queue = ok(operator.get(f"{BASE}/ads/review-queue"))
    assert queue["total"] == 2
    assert {(row["type"], row["id"]) for row in queue["items"]} == {
        ("CAMPAIGN", campaign),
        ("CREATIVE", creative),
    }
    assert {row["advertiser_name"] for row in queue["items"]} == {"브랜드"}
    waiting = ok(operator.get(f"{BASE}/ad-campaigns?review_status=pending"))["items"]
    assert [row["id"] for row in waiting] == [campaign]
    assert ok(operator.get(f"{BASE}/ad-campaigns?review_status=approved"))["items"] == []
    # 승인한 소재가 없으면 캠페인을 승인할 수 없다.
    early = approve_campaign(operator, campaign)
    assert (early.status_code, early.json()["code"]) == (409, "NO_APPROVED_CREATIVE")
    ok(approve_creative(operator, creative))
    done = ok(approve_campaign(operator, campaign))
    assert (done["review_status"], done["delivery_status"]) == ("APPROVED", "EXHAUSTED")
    assert shown(client) == []

    ok(credit(boss, advertiser), 201)
    assert state(site, campaign) == ("APPROVED", "ACTIVE", "active")
    [slot] = shown(client)
    landing = slot["creative"]["landing"]
    assert (landing["type"], landing["url"], landing["post_id"]) == ("url", LINK, None)


def test_submit_needs_an_enabled_group_and_creative(site, made):
    campaign, group, creative = made
    path = f"{SITE}/campaigns/{campaign}/submit"
    for target in (f"ad-groups/{group}", f"ad-creatives/{creative}"):
        ok(site.patch(f"{SITE}/{target}", json={"enabled": False}))
        refused = site.post(path)
        assert (refused.status_code, refused.json()["code"]) == (409, "NO_CREATIVE")
        ok(site.patch(f"{SITE}/{target}", json={"enabled": True}))
    ok(site.post(path))


def test_nothing_can_be_edited_while_in_review(site, made):
    campaign, group, creative = made
    ok(site.post(f"{SITE}/campaigns/{campaign}/submit"))
    for path, body in (
        (f"campaigns/{campaign}", {"name": "새 이름"}),
        (f"ad-groups/{group}", {"enabled": False}),
        (f"ad-creatives/{creative}", {"headline": "새 제목"}),
    ):
        refused = site.patch(f"{SITE}/{path}", json=body)
        assert (refused.status_code, refused.json()["code"]) == (409, "INVALID_TRANSITION")
    more = site.post(f"{SITE}/ad-groups/{group}/creatives", json=copy())
    assert more.status_code == 409


def test_rejected_ad_can_be_fixed_and_sent_again(site, operator, made):  # noqa: F811
    campaign, _, creative = made
    ok(site.post(f"{SITE}/campaigns/{campaign}/submit"))
    path = f"{BASE}/ad-creatives/{creative}/review"
    body = {"decision": "REJECTED", "review_version": 1}
    assert operator.patch(path, json=body).status_code == 422  # 이유가 없다
    ok(operator.patch(path, json=body | {"reason": "과장 문구"}))
    # 심사할 소재가 남지 않으면 캠페인도 함께 돌려보낸다. 아니면 광고주가 고칠 수 없다.
    data = ok(site.get(f"{SITE}/campaigns/{campaign}"))
    assert (data["review_status"], data["state"], data["review_note"]) == (
        "REJECTED",
        "rejected",
        "과장 문구",
    )
    fixed = ok(site.patch(f"{SITE}/ad-creatives/{creative}", json={"headline": "새 문구"}))
    assert (fixed["review_status"], fixed["review_version"]) == ("DRAFT", 2)
    assert state(site, campaign)[0] == "DRAFT"
    ok(site.post(f"{SITE}/campaigns/{campaign}/submit"))
    assert approve_creative(operator, creative, 1).status_code == 409  # 예전 내용
    ok(approve_creative(operator, creative, 2))
    ok(approve_campaign(operator, campaign))


def test_changes_after_approval_need_another_review(site, operator, client, live):  # noqa: F811
    campaign, group, creative = live
    ok(site.patch(f"{SITE}/ad-creatives/{creative}", json={"name": "이름만"}))
    assert len(shown(client)) == 1
    changed = ok(site.patch(f"{SITE}/ad-creatives/{creative}", json={"body": "새 설명"}))
    assert changed["review_status"] == "DRAFT"
    assert shown(client) == []
    # 캠페인은 승인된 채로 소재만 다시 심사받는다.
    assert ok(site.post(f"{SITE}/campaigns/{campaign}/submit"))["review_status"] == "APPROVED"
    ok(approve_creative(operator, creative, 2))
    assert len(shown(client)) == 1
    ok(site.patch(f"{SITE}/campaigns/{campaign}", json={"daily_budget": 12_000}))
    assert state(site, campaign) == ("DRAFT", "NOT_STARTED", "preparing")
    assert shown(client) == []


def test_turning_off_a_creative_stops_it_without_review(site, client, live):
    _, group, creative = live
    for target in (f"ad-creatives/{creative}", f"ad-groups/{group}"):
        ok(site.patch(f"{SITE}/{target}", json={"enabled": False}))
        assert shown(client) == []
        ok(site.patch(f"{SITE}/{target}", json={"enabled": True}))
        assert len(shown(client)) == 1


@pytest.mark.parametrize(
    "wrong",
    [
        {"daily_budget": 0},
        {"daily_budget": 99},  # 클릭 한 번 값보다 적다
        {"daily_budget": 200_000},
        {"ends_at": iso(days=-1)},
        {"objective": "AWARENESS"},
        {"bid_amount": 1},
        {"name": " "},
    ],
)
def test_wrong_campaign_is_refused(site, wrong):
    assert site.post(f"{SITE}/campaigns", json=draft(**wrong)).status_code == 422


@pytest.mark.parametrize(
    "wrong",
    [
        {"landing_url": "http://example.com"},
        {"landing_url": "javascript:alert(1)"},
        {"landing_url": "https://"},
        {"landing_url": "https://user:pw@example.com"},
        {"landing_url": "https://exa mple.com"},
        {"landing_url": "https://example.com/" + "a" * 500},
        {"landing_url": None},
        {"landing_type": "profile"},
        {"landing_type": "post"},
        {"link_type": "game"},
        {"headline": "가" * 41},
        {"media_id": 999},
    ],
)
def test_wrong_creative_is_refused(site, made, wrong):
    path = f"{SITE}/ad-groups/{made[1]}/creatives"
    assert site.post(path, json=copy(**wrong)).status_code == 422


def test_total_budget_cannot_go_below_spend(site, live, auth_client):
    campaign = live[0]
    click(auth_client, shown(auth_client)[0]["impression_token"])
    assert ok(site.get(f"{SITE}/campaigns/{campaign}"))["spend"] == 100
    path = f"{SITE}/campaigns/{campaign}"
    body = {"total_budget": 99, "daily_budget": 99}
    assert site.patch(path, json=body).status_code == 422


def test_other_advertisers_rows_are_not_found(
    site,
    boss,
    made,
    new_client,
    advertiser_client,
):
    campaign, group, creative = made
    signed_up(new_client(), "brand2")
    ok(boss.post(f"{BASE}/advertisers", json={"name": "다른", "handle": "brand2"}), 201)
    login = {"email": "brand2@example.com", "password": PASSWORD}
    ok(advertiser_client.post("/api/auth/login", json=login))
    api = advertiser_client
    assert api.patch(f"{SITE}/campaigns/{campaign}", json={"name": "x"}).status_code == 404
    assert api.post(f"{SITE}/campaigns/{campaign}/submit").status_code == 404
    assert api.get(f"{SITE}/campaigns/{campaign}/groups").status_code == 404
    assert api.post(f"{SITE}/campaigns/{campaign}/groups", json=group_body()).status_code == 404
    for path in (f"ad-groups/{group}", f"ad-creatives/{creative}"):
        assert api.get(f"{SITE}/{path}").status_code == 404
        assert api.patch(f"{SITE}/{path}", json={"enabled": False}).status_code == 404
    assert api.get(f"{SITE}/ad-groups/{group}/creatives").status_code == 404
    assert api.post(f"{SITE}/ad-groups/{group}/creatives", json=copy()).status_code == 404


def test_campaign_list_is_paged_and_searched(site):
    for name in ("봄 할인", "여름 할인", "가을 소식"):
        ok(site.post(f"{SITE}/campaigns", json=draft(name=name)), 201)
    first = ok(site.get(f"{SITE}/campaigns?size=2"))
    assert (first["page"], first["size"], first["total"]) == (1, 2, 3)
    assert [row["name"] for row in first["items"]] == ["가을 소식", "여름 할인"]
    second = ok(site.get(f"{SITE}/campaigns?size=2&page=2"))
    assert [row["name"] for row in second["items"]] == ["봄 할인"]
    assert ok(site.get(f"{SITE}/campaigns?q=할인"))["total"] == 2
    assert ok(site.get(f"{SITE}/campaigns?status=PENDING"))["total"] == 0
    assert ok(site.get(f"{SITE}/campaigns?status=DRAFT"))["total"] == 3


# ---- 관심사 ----


def test_interest_group_is_general_ad_for_other_members(
    site,
    operator,  # noqa: F811
    boss,
    advertiser,  # noqa: F811
    auth_client,
    other_client,
    client,
    engine,
):
    with Session(engine) as db:
        tag = Hashtag(name="고양이", display_name="고양이")
        db.add_all([tag, AdInterest(code="pets", name="반려동물")])
        db.add(AdInterest(code="old", name="지난 관심사", is_active=False))
        db.flush()
        db.add(AdInterestHashtag(interest_code="pets", hashtag_id=tag.id))
        post = db.scalar(select(Post).limit(1))
        db.add(PostHashtag(post_id=post.id, hashtag_id=tag.id))
        fan = db.scalar(select(User.id).where(User.handle == "tester1"))
        db.add(PostLike(user_id=fan, post_id=post.id))
        db.commit()
    options = ok(site.get(f"{SITE}/targeting/options"))
    assert options["interests"] == [{"id": "pets", "name": "반려동물"}]
    assert [row["id"] for row in options["placements"]] == ["FEED"]

    campaign = ok(site.post(f"{SITE}/campaigns", json=draft()), 201)["campaign_id"]
    path = f"{SITE}/campaigns/{campaign}/groups"
    for code in ("none", "old"):
        wrong = group_body(targeting={"interest_ids": [code], "placements": ["FEED"]})
        assert site.post(path, json=wrong).status_code == 422
    pets = group_body(targeting={"interest_ids": ["pets"], "placements": ["FEED"]})
    group = ok(site.post(path, json=pets), 201)
    assert group["targeting"] == {"interest_ids": ["pets"], "placements": ["FEED"]}
    creative = ok(site.post(f"{SITE}/ad-groups/{group['group_id']}/creatives", json=copy()), 201)[
        "creative_id"
    ]
    [seen] = ok(operator.get(f"{BASE}/ad-campaigns/{campaign}/groups"))["items"]
    assert seen["targets"] == [{"type": "interest", "id": "pets", "name": "반려동물"}]
    ok(site.post(f"{SITE}/campaigns/{campaign}/submit"))
    ok(approve_creative(operator, creative))
    ok(approve_campaign(operator, campaign))
    ok(credit(boss, advertiser), 201)
    assert why(auth_client, shown(auth_client)) == ["interest"]
    # 관심이 없는 회원에게는 일반 광고로 나가고, 비회원에게는 나가지 않는다.
    assert why(other_client, shown(other_client)) == ["general"]
    assert shown(client) == []
    # 대상을 바꾸면 다시 심사받는다.
    everyone = {"targeting": {"interest_ids": [], "placements": ["FEED"]}}
    changed = ok(site.patch(f"{SITE}/ad-groups/{group['group_id']}", json=everyone))
    assert changed["targeting"]["interest_ids"] == []
    assert state(site, campaign)[0] == "DRAFT"


def test_tag_group_is_general_ad_for_members_who_do_not_like_the_tag(
    site,
    operator,  # noqa: F811
    boss,
    advertiser,  # noqa: F811
    auth_client,
    other_client,
    client,
    engine,
):
    with Session(engine) as db:
        cat = Hashtag(name="cat", display_name="Cat")
        db.add_all([cat, Hashtag(name="category", display_name="category")])
        db.add(Hashtag(name="catbad", display_name="catbad", review_status="rejected"))
        db.flush()
        post = db.scalar(select(Post).limit(1))
        bad = db.scalar(select(Hashtag.id).where(Hashtag.name == "catbad"))
        for tag_id in (cat.id, bad):
            db.add(PostHashtag(post_id=post.id, hashtag_id=tag_id))
        fan = db.scalar(select(User.id).where(User.handle == "tester1"))
        db.add(PostLike(user_id=fan, post_id=post.id))
        db.commit()
    # 글에 쓴 태그만 추천하고, 운영팀이 막은 태그는 추천하지 않는다.
    found = lambda q: ok(site.get(f"{SITE}/targeting/tags", params={"q": q}))["items"]  # noqa: E731
    assert found("#CAT") == found("") == ["Cat"]
    assert found("%") == []

    campaign = ok(site.post(f"{SITE}/campaigns", json=draft()), 201)["campaign_id"]
    path = f"{SITE}/campaigns/{campaign}/groups"
    for name in ("catbad", "#", "가" * 51):
        assert site.post(path, json=group_body(targeting={"tags": [name]})).status_code == 422
    group = ok(site.post(path, json=group_body(targeting={"tags": ["#cat", "Cat"]})), 201)
    assert group["targeting"] == {"interest_ids": [], "placements": ["FEED"], "tags": ["Cat"]}
    # 아직 아무도 쓰지 않은 태그도 직접 적을 수 있다.
    typed = {"targeting": {"tags": ["Cat", "#새태그", "새태그"]}}
    changed = ok(site.patch(f"{SITE}/ad-groups/{group['group_id']}", json=typed))
    assert changed["targeting"]["tags"] == ["Cat", "새태그"]
    with Session(engine) as db:
        made = db.scalars(select(Hashtag).where(Hashtag.name == "새태그")).one()
        assert (made.display_name, made.review_status) == ("새태그", "pending")
    creative = ok(site.post(f"{SITE}/ad-groups/{group['group_id']}/creatives", json=copy()), 201)[
        "creative_id"
    ]
    ok(site.post(f"{SITE}/campaigns/{campaign}/submit"))
    ok(approve_creative(operator, creative))
    ok(approve_campaign(operator, campaign))
    ok(credit(boss, advertiser), 201)
    assert why(auth_client, shown(auth_client)) == ["interest"]
    # 관심이 없는 회원에게는 일반 광고로 나가고, 비회원에게는 나가지 않는다.
    assert why(other_client, shown(other_client)) == ["general"]
    assert shown(client) == []


def test_reactions_do_not_look_like_a_linked_post(site, operator, auth_client, live):  # noqa: F811
    """광고용 글은 반응만 모은다. 광고주와 관리자에게는 여전히 외부 주소 광고다."""
    post_id = shown(auth_client)[0]["post"]["id"]
    row = ok(site.get(f"{SITE}/ad-creatives/{live[2]}"))
    assert (row["post_id"], row["post_title"], row["landing_url"]) == (None, None, LINK)
    detail = ok(site.get(f"{SITE}/campaigns/{live[0]}"))
    assert (detail["post_id"], detail["post_title"]) == (None, None)
    item = ok(operator.get(f"{BASE}/ad-creatives/{live[2]}"))
    assert (item["landing_post_id"], item["post_title"], item["post_status"]) == (None, None, None)
    # 주소를 고쳐 다시 승인받아도 반응은 이어진다.
    ok(site.patch(f"{SITE}/ad-creatives/{live[2]}", json={"landing_url": LINK + "/2"}))
    ok(site.post(f"{SITE}/campaigns/{live[0]}/submit"))
    ok(approve_creative(operator, live[2], 2))
    assert shown(auth_client)[0]["post"]["id"] == post_id


# ---- 광고 유형 ----


def test_type_reaches_the_feed_and_needs_review(site, operator, auth_client, live):  # noqa: F811
    """유형은 피드까지 가고, 바꾸면 다시 심사받는다. 기존 광고는 site다."""
    path = f"{SITE}/ad-creatives/{live[2]}"
    landing = shown(auth_client)[0]["creative"]["landing"]
    assert (landing["type"], landing["url"], landing["link_type"]) == ("url", LINK, "site")
    row = ok(site.patch(path, json={"link_type": "recruit"}))
    assert (row["link_type"], row["landing_url"], row["review_status"]) == (
        "recruit",
        LINK,
        "DRAFT",
    )
    assert shown(auth_client) == []
    ok(site.post(f"{SITE}/campaigns/{live[0]}/submit"))
    assert ok(operator.get(f"{BASE}/ad-creatives/{live[2]}"))["link_type"] == "recruit"
    ok(approve_creative(operator, live[2], 2))
    assert shown(auth_client)[0]["creative"]["landing"]["link_type"] == "recruit"


def test_link_and_profile_can_be_switched(site, operator, auth_client, live):  # noqa: F811
    path = f"{SITE}/ad-creatives/{live[2]}"
    row = ok(site.patch(path, json={"landing_type": "profile"}))
    assert (row["landing_type"], row["landing_url"]) == ("profile", None)
    ok(site.post(f"{SITE}/campaigns/{live[0]}/submit"))
    ok(approve_creative(operator, live[2], 2))
    landing = shown(auth_client)[0]["creative"]["landing"]
    assert (landing["type"], landing["url"], landing["link_type"]) == ("profile", None, None)
    # 외부 링크로 되돌리려면 주소가 있어야 한다.
    assert site.patch(path, json={"landing_type": "url"}).status_code == 422
    both = {"landing_type": "profile", "landing_url": LINK}
    assert site.patch(path, json=both).status_code == 422
    row = ok(site.patch(path, json={"landing_type": "url", "landing_url": LINK}))
    assert (row["landing_type"], row["landing_url"]) == ("url", LINK)


def test_profile_ad_needs_no_link(site, made):
    body = copy(landing_type="profile")
    del body["landing_url"]
    row = ok(site.post(f"{SITE}/ad-groups/{made[1]}/creatives", json=body), 201)
    assert (row["landing_type"], row["landing_url"]) == ("profile", None)


# ---- 이미지 ----


def png() -> bytes:
    data = io.BytesIO()
    Image.new("RGB", (900, 600), "navy").save(data, "PNG")
    return data.getvalue()


def test_uploaded_image_is_attached_and_replaced(site, made, engine, tmp_path, monkeypatch):
    monkeypatch.setattr(advertiser_settings, "media_root", str(tmp_path))
    upload = lambda: ok(  # noqa: E731
        site.post(f"{SITE}/media", files={"file": ("a.png", png(), "image/png")}), 201
    )
    first, second = upload(), upload()
    assert (first["width"], first["height"]) == (900, 600)
    assert len([path for path in tmp_path.rglob("*.webp")]) == 4
    path = f"{SITE}/ad-creatives/{made[2]}"
    changed = ok(site.patch(path, json={"media_id": first["media_id"]}))
    assert changed["image_url"] and changed["review_version"] == 2
    # 이미 쓴 사진은 다른 소재에 붙일 수 없다.
    again = copy(media_id=first["media_id"])
    assert site.post(f"{SITE}/ad-groups/{made[1]}/creatives", json=again).status_code == 422
    ok(site.patch(path, json={"media_id": second["media_id"]}))
    with Session(engine) as db:
        rows = {row.id: row.status for row in db.scalars(select(MediaAsset))}
    assert rows == {first["media_id"]: "deleted", second["media_id"]: "attached"}
    assert len([path for path in tmp_path.rglob("*.webp")]) == 2
    bad = site.post(f"{SITE}/media", files={"file": ("a.txt", b"hello", "image/png")})
    assert (bad.status_code, bad.json()["code"]) == (422, "UNSUPPORTED_MEDIA")


# ---- 잔액과 과금 ----


def test_click_moves_balance_ledger_and_budget_together(
    site,
    auth_client,
    live,
    engine,
    advertiser,  # noqa: F811
):
    campaign, _, creative = live
    token = shown(auth_client)[0]["impression_token"]
    click(auth_client, token, token)
    summary = ok(site.get(f"{SITE}/billing/summary"))
    assert (summary["currency"], summary["is_simulated"]) == ("KRW", True)
    assert (summary["balance"], summary["total_spend"]) == (9_900, 100)
    assert summary["campaign_budget"] == 100_000
    page = ok(site.get(f"{SITE}/billing/transactions"))
    assert [(r["type"], r["amount"], r["balance_after"]) for r in page["items"]] == [
        ("CLICK_CHARGE", -100, 9_900),
        ("VIRTUAL_CREDIT", 10_000, 10_000),
    ]
    assert (page["items"][0]["campaign_id"], page["items"][0]["creative_id"]) == (
        campaign,
        creative,
    )
    assert "tester1" not in str(page) and "impression" not in str(page)
    assert ok(site.get(f"{SITE}/billing/transactions?type=CLICK_CHARGE"))["total"] == 1
    today = (utcnow() + timedelta(hours=9)).date()
    old = f"from={today - timedelta(days=5)}&to={today}"
    assert ok(site.get(f"{SITE}/billing/transactions?{old}"))["total"] == 0
    with Session(engine) as db:
        assert db.get(AdAccount, advertiser).balance == 9_900
        assert db.scalar(select(AdDailyDelivery.spend)) == 100


def test_ad_stops_when_balance_runs_out(site, boss, auth_client, new_client, live, engine):
    with Session(engine) as db:
        db.execute(update(AdAccount).values(balance=150))
        db.commit()
    people = [auth_client, signed_up(new_client(), "reader1"), signed_up(new_client(), "reader2")]
    tokens = [shown(api)[0]["impression_token"] for api in people]
    for api, token in zip(people, tokens, strict=True):
        click(api, token)
    with Session(engine) as db:
        charged = [row.charged for row in db.scalars(select(AdClick).order_by(AdClick.clicked_at))]
        assert sorted(charged) == [0, 50, 100]
        assert db.scalar(select(AdAccount.balance)) == 0
        spent = db.scalars(select(AdTransaction.amount).where(AdTransaction.amount < 0)).all()
        assert sum(spent) == -150
    assert shown(auth_client) == []
    assert state(site, live[0]) == ("APPROVED", "EXHAUSTED", "exhausted")


def test_price_is_fixed_when_approved(site, auth_client, live, engine):
    with Session(engine) as db:
        policy = AdPolicy(cpc_amount=300, review_guide="새 기준", effective_from=utcnow())
        db.add(policy)
        db.commit()
    click(auth_client, shown(auth_client)[0]["impression_token"])
    assert ok(site.get(f"{SITE}/billing/summary"))["total_spend"] == 100


def test_credit_is_given_once_per_key(boss, operator, advertiser, engine):  # noqa: F811
    first = ok(credit(boss, advertiser, 5_000, "same-key"), 201)
    assert (first["balance_after"], first["is_simulated"]) == (5_000, True)
    assert ok(credit(boss, advertiser, 5_000, "same-key"), 201) == first
    changed = credit(boss, advertiser, 6_000, "same-key")
    assert (changed.status_code, changed.json()["code"]) == (409, "IDEMPOTENCY_CONFLICT")
    with Session(engine) as db:
        assert db.get(AdAccount, advertiser).balance == 5_000
    assert credit(operator, advertiser).status_code == 403
    body = {"advertiser_id": advertiser, "type": "VIRTUAL_CREDIT", "amount": 1, "reason": "x"}
    assert boss.post(f"{BASE}/ads/billing/adjustments", json=body).status_code == 422
    assert credit(boss, advertiser, 0).status_code == 422
    assert credit(boss, 999).status_code == 404


EXPORT = f"{BASE}/ads/billing/transactions/export"


def ledger_csv(api, **params):
    response = api.get(EXPORT, params=params)
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/csv")
    assert response.headers["cache-control"] == "no-store"
    assert 'filename="tmi-ad-billing.csv"' in response.headers["content-disposition"]
    assert response.content.startswith(b"\xef\xbb\xbf")
    assert response.content.count(b"\xef\xbb\xbf") == 1
    return list(csv.DictReader(io.StringIO(response.content.decode("utf-8-sig"))))


def test_ledger_csv_access_and_empty_list(manager, operator):  # noqa: F811
    assert operator.get(EXPORT).status_code == 403
    assert ledger_csv(manager) == []
    assert manager.get(EXPORT, params={"type": "OTHER"}).status_code == 422


def test_ledger_csv_streams_without_private_fields(boss, advertiser, engine):  # noqa: F811
    with Session(engine) as db:
        db.add_all(
            AdTransaction(
                advertiser_id=advertiser,
                type="virtual_credit",
                amount=1,
                balance_after=i,
                reason="=private_note",
                idempotency_key=f"internal-key-{i}",
            )
            for i in range(1, 502)
        )
        db.commit()
    rows = ledger_csv(boss)
    assert [int(row["거래 후 잔액(가상 원)"]) for row in rows] == list(range(501, 0, -1))
    assert "private_note" not in str(rows) and "internal-key" not in str(rows)


def test_ledger_csv_all_pages_and_kst_boundaries(boss, advertiser, engine):  # noqa: F811
    for _ in range(21):
        ok(credit(boss, advertiser, 100), 201)
    with Session(engine) as db:
        entries = db.scalars(select(AdTransaction).order_by(AdTransaction.id)).all()
        for entry in entries:
            entry.created_at = datetime(2026, 12, 28, 15)
        entries[0].created_at -= timedelta(seconds=1)
        entries[-1].created_at += timedelta(days=1)
        db.commit()
    listing = ok(boss.get(f"{BASE}/ads/billing/transactions"))
    rows = ledger_csv(boss, advertiser_id=advertiser, type="VIRTUAL_CREDIT")
    assert len(rows) == listing["total"] == 21
    assert len(listing["items"]) == 20
    assert all(row["금액(가상 원)"] == "100" for row in rows)
    assert ledger_csv(boss, advertiser_id=advertiser + 1) == []
    period = {"from": "2026-12-29", "to": "2026-12-30"}
    selected = ledger_csv(boss, **period)
    assert selected == rows[1:-1]
    assert selected[0]["거래 시각(KST)"] == "2026-12-29 00:00:00"
    assert [int(r["거래 번호"]) for r in selected] == [
        r["transaction_id"]
        for r in ok(boss.get(f"{BASE}/ads/billing/transactions", params=period))["items"]
    ]


def test_charge_is_reversed_once(site, boss, auth_client, live, advertiser, engine):  # noqa: F811
    click(auth_client, shown(auth_client)[0]["impression_token"])
    rows = ok(boss.get(f"{BASE}/ads/billing/transactions?type=CLICK_CHARGE"))["items"]
    body = {
        "advertiser_id": advertiser,
        "type": "CLICK_REVERSAL",
        "original_transaction_id": rows[0]["transaction_id"],
        "reason": "무효 클릭",
    }
    path = f"{BASE}/ads/billing/adjustments"
    done = ok(boss.post(path, json=body, headers={"Idempotency-Key": "r1"}), 201)
    assert (done["amount"], done["balance_after"]) == (100, 10_000)
    (charge,) = ledger_csv(boss, campaign_id=live[0], type="CLICK_CHARGE")
    (reversal,) = ledger_csv(boss, type="CLICK_REVERSAL")
    assert charge["취소 여부"] == "예" and charge["금액(가상 원)"] == "-100"
    assert reversal["원거래 번호"] == charge["거래 번호"]
    assert reversal["금액(가상 원)"] == "100"
    assert ledger_csv(boss, campaign_id=live[0] + 1) == []
    assert ok(boss.post(path, json=body, headers={"Idempotency-Key": "r1"}), 201) == done
    again = boss.post(path, json=body, headers={"Idempotency-Key": "r2"})
    assert (again.status_code, again.json()["code"]) == (409, "ALREADY_REVERSED")
    wrong = body | {"original_transaction_id": done["transaction_id"]}
    assert boss.post(path, json=wrong, headers={"Idempotency-Key": "r3"}).status_code == 404
    assert ok(site.get(f"{SITE}/billing/summary"))["total_spend"] == 0
    # 예산도 돌려준다.
    assert ok(site.get(f"{SITE}/campaigns/{live[0]}"))["spend"] == 0
    total = ok(boss.get(f"{BASE}/ads/billing/summary"))
    assert (total["credited"], total["charged"], total["reversed"], total["balance"]) == (
        10_000,
        100,
        100,
        10_000,
    )


def test_report_shows_spend_by_each_unit(site, auth_client, live):
    campaign, group, creative = live
    click(auth_client, shown(auth_client)[0]["impression_token"])
    today = (utcnow() + timedelta(hours=9)).date()
    path = f"{SITE}/reports?from={today}&to={today + timedelta(days=1)}"
    for unit, row_id in (("campaign", campaign), ("group", group), ("creative", creative)):
        data = ok(site.get(f"{path}&group_by={unit}"))
        assert (data["group_by"], data["total"]) == (unit, 1)
        [row] = data["items"]
        assert (row["id"], row["spend"], row["avg_cpc"]) == (row_id, 100, 100)
        # 아직 집계하지 않은 숫자는 0이 아니라 없음이다.
        assert row["ctr"] is None and row["cpm"] is None and row["results"] is None
    [day] = ok(site.get(f"{path}&group_by=day"))["items"]
    assert (day["date"], day["spend"], day["served"]) == (str(today), 100, 1)
    assert ok(site.get(f"{path}&campaign_id={campaign + 1}"))["items"] == []


def test_dashboard_shows_balance_and_spend(site, auth_client, live):
    click(auth_client, shown(auth_client)[0]["impression_token"])
    data = ok(site.get(f"{SITE}/dashboard?days=7"))
    assert (data["balance"], data["spend"], data["served"]) == (9_900, 100, 1)
    assert data["campaigns"] == {"ACTIVE": 1}


# ---- 운영자 조치 ----


def test_forced_stop_and_restore(site, operator, client, live):  # noqa: F811
    campaign = live[0]
    path = f"{BASE}/ad-campaigns/{campaign}"
    assert operator.post(f"{path}/suspend", json={"reason": " "}).status_code == 422
    stopped = ok(operator.post(f"{path}/suspend", json={"reason": "비정상 클릭"}))
    assert stopped["delivery_status"] == "SUSPENDED"
    assert shown(client) == []
    data = ok(site.get(f"{SITE}/campaigns/{campaign}"))
    assert (data["state"], data["review_note"]) == ("suspended", "비정상 클릭")
    for step in ("pause", "resume"):
        assert site.post(f"{SITE}/campaigns/{campaign}/{step}").status_code == 409
    assert site.patch(f"{SITE}/campaigns/{campaign}", json={"name": "x"}).status_code == 409
    assert operator.post(f"{path}/suspend", json={"reason": "또"}).status_code == 409
    assert (
        ok(operator.post(f"{path}/restore", json={"reason": "소명"}))["delivery_status"] == "ACTIVE"
    )
    assert len(shown(client)) == 1


def test_suspended_advertiser_sees_the_reason(
    site,
    boss,
    client,
    live,
    advertiser,  # noqa: F811
):
    path = f"{BASE}/advertisers/{advertiser}"
    # 상태는 사유를 남기는 정지·해제로만 바꾼다.
    assert boss.patch(path, json={"status": "suspended"}).status_code == 422
    done = ok(boss.post(f"{path}/suspend", json={"reason": "정책 위반"}))
    assert (done["status"], done["suspend_reason"]) == ("SUSPENDED", "정책 위반")
    assert shown(client) == []
    assert site.get(f"{SITE}/campaigns").json()["code"] == "ADVERTISER_SUSPENDED"
    profile = ok(site.get(f"{SITE}/profile"))
    assert (profile["status"], profile["suspend_reason"]) == ("SUSPENDED", "정책 위반")
    assert site.patch(f"{SITE}/profile", json={"contact_name": "x"}).status_code == 403
    assert boss.post(f"{path}/suspend", json={"reason": "또"}).status_code == 409
    assert ok(boss.post(f"{path}/restore", json={"reason": "해결"}))["suspend_reason"] is None
    assert len(shown(client)) == 1


def test_advertiser_edits_only_own_contact(site):
    body = {"company_name": "새 회사", "contact_name": "담당", "contact_phone": "02-123-4567"}
    data = ok(site.patch(f"{SITE}/profile", json=body))
    assert {name: data[name] for name in body} == body
    assert (data["email"], data["status"]) == ("brand1@example.com", "APPROVED")
    assert ok(site.patch(f"{SITE}/profile", json={"contact_phone": None}))["contact_phone"] is None
    for wrong in ({}, {"balance": 1}, {"status": "APPROVED"}, {"company_name": None}):
        assert site.patch(f"{SITE}/profile", json=wrong).status_code == 422


def test_manager_cannot_skip_review_of_an_advertisers_campaign(boss, live, site):
    ok(site.patch(f"{SITE}/campaigns/{live[0]}", json={"name": "바꾼 이름"}))
    assert boss.post(f"{BASE}/ad-campaigns/{live[0]}/submit").status_code == 409


def test_roles_of_new_admin_routes(site, operator, manager, live, advertiser):  # noqa: F811
    decision = {"decision": "APPROVED", "reason": ""}
    # 광고관리자는 심사할 수 없고, 운영자는 광고주를 정지할 수 없다.
    path = f"{BASE}/ad-campaigns/{live[0]}"
    assert operator.get(path).status_code == 200
    assert operator.get(f"{path}/groups").json()["items"][0]["name"] == "모든 회원"
    assert ok(operator.get(f"{BASE}/ad-creatives/{live[2]}"))["landing_url"] == LINK
    assert ok(operator.get(f"{BASE}/ads/policies"))["cpc_amount"] == 100
    suspend = f"{BASE}/advertisers/{advertiser}/suspend"
    assert operator.post(suspend, json={"reason": "x"}).status_code == 403
    assert site.patch(f"{path}/review", json=decision).status_code == 404


def test_admin_dashboard_counts_everything(boss, auth_client, live):
    click(auth_client, shown(auth_client)[0]["impression_token"])
    data = ok(boss.get(f"{BASE}/ads/dashboard?days=7"))
    assert data["campaigns"] == {"ACTIVE": 1}
    assert data["waiting"] == {"campaigns": 0, "creatives": 0}
    assert (data["served"], data["spend"], data["balance"]) == (1, 100, 9_900)
    assert len(data["daily"]) == 7


def test_review_period_does_not_eat_promotion_days(
    brand,  # noqa: F811
    site,
    operator,  # noqa: F811
    engine,
):
    """SNS에서 며칠 동안 홍보할지만 고른 광고는 승인된 때부터 그 기간을 센다."""
    post = ok(brand.post("/api/posts", json={"title": "신메뉴", "content": "본문"}), 201)["id"]
    body = {"post_id": post, "headline": "신메뉴", "body": "라떼", "days": 7}
    campaign = ok(brand.post("/api/ads/campaigns", json=body), 201)["id"]
    with Session(engine) as db:
        row = db.get(AdCampaign, campaign)
        assert (row.review_status, row.bid_type, row.bid_amount) == ("pending", "cpc", 100)
        row.starts_at, row.ends_at = utcnow() - timedelta(days=9), utcnow() - timedelta(days=2)
        db.commit()
    creative = ok(operator.get(f"{BASE}/ad-campaigns/{campaign}"))["groups"][0]["creatives"][0]
    ok(approve_creative(operator, creative["id"]))
    ok(approve_campaign(operator, campaign))
    with Session(engine) as db:
        row = db.get(AdCampaign, campaign)
        assert row.ends_at - row.starts_at == timedelta(days=7)
        assert row.ends_at > utcnow() + timedelta(days=6)


def test_password_changed_on_the_ad_site_works_on_sns(site, brand, new_client):  # noqa: F811
    path = "/api/me/password"
    body = {"current_password": PASSWORD, "new_password": "brand-new-pass"}
    wrong = site.patch(path, json=body | {"current_password": "wrong-pass"})
    assert (wrong.status_code, wrong.json()["code"]) == (422, "INVALID_PASSWORD")
    assert site.patch(path, json=body | {"new_password": "short"}).status_code == 422
    assert brand.get("/api/auth/me").status_code == 200

    assert site.patch(path, json=body).status_code == 204
    # 지금 쓰는 기기와 SNS까지 모두 로그아웃된다.
    assert site.get("/api/auth/me").status_code == 401
    assert brand.get("/api/auth/me").status_code == 401
    assert site.patch(path, json=body).status_code == 401
    login = {"email": "brand1@example.com", "password": "brand-new-pass"}
    ok(new_client().post("/api/auth/login", json=login))
    ok(site.post("/api/auth/login", json=login))
