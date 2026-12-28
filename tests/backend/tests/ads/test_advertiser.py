"""광고주가 직접 하는 일: SNS에서 게시물 홍보, 광고주 사이트에서 집행과 성과 확인 (#221)."""

from datetime import timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from tests.ads.test_admin import BASE, advertiser, brand, manager, ok, operator  # noqa: F401
from tests.helpers import PASSWORD, signed_up
from tmi_sns.db.base import utcnow
from tmi_sns.modules.ads.models import AdCampaign, AdCreative, AdDailyDelivery, AdGroupTarget
from tmi_sns.modules.posts.models import MediaAsset

ADS = "/api/ads/campaigns"
SITE = "/api/advertiser"


@pytest.fixture
def post_id(brand, advertiser) -> int:  # noqa: F811
    body = {"title": "겨울 신메뉴", "content": "따뜻한 라떼가 나왔어요 #카페"}
    return ok(brand.post("/api/posts", json=body), 201)["id"]


def promotion(post_id: int, **changes) -> dict:
    copy = {"post_id": post_id, "headline": "겨울 신메뉴", "body": "따뜻한 라떼", "days": 7}
    return copy | changes


@pytest.fixture
def campaign_id(brand, post_id) -> int:  # noqa: F811
    return ok(brand.post(ADS, json=promotion(post_id)), 201)["id"]


@pytest.fixture
def site(brand, advertiser_client):  # noqa: F811
    login = {"email": "brand1@example.com", "password": PASSWORD}
    ok(advertiser_client.post("/api/auth/login", json=login))
    return advertiser_client


def judge(operator, engine, decision: str, note: str = "") -> None:  # noqa: F811
    with Session(engine) as db:
        row = db.scalar(select(AdCreative).order_by(AdCreative.id.desc()))
        body = {"decision": decision, "version": row.version, "note": note}
        ok(operator.patch(f"{BASE}/ad-creatives/{row.id}/review", json=body))


def state(client, path: str) -> str:
    return ok(client.get(path))["items"][0]["state"]


def test_only_registered_advertisers_see_ad_tools(new_client, brand, manager, post_id):  # noqa: F811
    assert brand.get("/api/auth/me").json()["is_advertiser"] is True
    member = signed_up(new_client(), "member1")
    assert member.get("/api/auth/me").json()["is_advertiser"] is False
    assert member.get(ADS).status_code == 403
    assert member.post(ADS, json=promotion(post_id)).status_code == 403
    assert new_client().get(ADS).status_code == 401


def test_suspended_advertiser_loses_ad_tools(brand, manager, advertiser, post_id):  # noqa: F811
    ok(manager.patch(f"{BASE}/advertisers/{advertiser}", json={"status": "suspended"}))
    assert brand.get("/api/auth/me").json()["is_advertiser"] is False
    assert brand.post(ADS, json=promotion(post_id)).status_code == 403


def test_promotion_waits_for_review(brand, post_id, campaign_id, engine):  # noqa: F811
    row = ok(brand.get(ADS))["items"][0]
    assert (row["post_id"], row["headline"], row["state"]) == (post_id, "겨울 신메뉴", "in_review")
    with Session(engine) as db:
        assert db.get(AdCampaign, campaign_id).status == "draft"
        assert db.scalar(select(AdCreative)).review_status == "pending"


def test_same_post_cannot_be_promoted_twice(brand, post_id, campaign_id):  # noqa: F811
    again = brand.post(ADS, json=promotion(post_id))
    assert (again.status_code, again.json()["code"]) == (409, "ALREADY_PROMOTED")


def test_rejected_promotion_can_be_sent_again(  # noqa: F811
    brand,  # noqa: F811
    operator,  # noqa: F811
    post_id,
    campaign_id,
    engine,
):
    judge(operator, engine, "rejected", "효과를 단정하는 표현이 있습니다.")
    row = ok(brand.get(ADS))["items"][0]
    assert (row["state"], row["review_note"]) == ("rejected", "효과를 단정하는 표현이 있습니다.")
    ok(brand.post(ADS, json=promotion(post_id, headline="겨울 메뉴 소개")), 201)
    states = [item["state"] for item in ok(brand.get(ADS))["items"]]
    assert states == ["in_review", "ended"]


def test_only_own_public_posts_are_accepted(new_client, brand, post_id):  # noqa: F811
    other = signed_up(new_client(), "member2")
    theirs = ok(other.post("/api/posts", json={"title": "남의 글", "content": "본문"}), 201)["id"]
    assert brand.post(ADS, json=promotion(theirs)).status_code == 422
    assert brand.delete(f"/api/posts/{post_id}").status_code == 204
    assert brand.post(ADS, json=promotion(post_id)).status_code == 422


@pytest.mark.parametrize(
    "wrong", [{"days": 0}, {"days": 31}, {"headline": " "}, {"daily_budget": 1}, {"age": 20}]
)
def test_unknown_or_out_of_range_input_is_refused(brand, post_id, wrong):  # noqa: F811
    assert brand.post(ADS, json=promotion(post_id, **wrong)).status_code == 422


def test_interest_audience_uses_tags_of_the_post(brand, post_id, engine):  # noqa: F811
    ok(brand.post(ADS, json=promotion(post_id, audience="interest")), 201)
    with Session(engine) as db:
        assert [row.target_type for row in db.scalars(select(AdGroupTarget))] == ["tag"]
    plain = ok(brand.post("/api/posts", json={"title": "태그 없음", "content": "본문"}), 201)["id"]
    assert brand.post(ADS, json=promotion(plain, audience="interest")).status_code == 422


def test_advertiser_runs_an_approved_campaign(site, operator, campaign_id, engine):  # noqa: F811
    path = f"{SITE}/campaigns/{campaign_id}"
    early = site.post(f"{path}/start")
    assert (early.status_code, early.json()["code"]) == (409, "INVALID_STATE")
    judge(operator, engine, "approved")
    # 심사가 늦어져도 약속한 기간만큼 집행한다.
    with Session(engine) as db:
        row = db.get(AdCampaign, campaign_id)
        row.starts_at, row.ends_at = utcnow() - timedelta(days=9), utcnow() - timedelta(days=2)
        db.commit()
    assert state(site, f"{SITE}/campaigns") == "ready"
    for step, after in (("start", "active"), ("pause", "paused"), ("resume", "active")):
        assert ok(site.post(f"{path}/{step}"))["state"] == after
    with Session(engine) as db:
        row = db.get(AdCampaign, campaign_id)
        assert row.ends_at - row.starts_at == timedelta(days=7)
        assert row.ends_at > utcnow()
    assert ok(site.post(f"{path}/end"))["state"] == "ended"
    assert site.post(f"{path}/resume").status_code == 409


def test_other_advertisers_campaign_is_not_found(  # noqa: F811
    site,
    manager,  # noqa: F811
    new_client,
    campaign_id,
    advertiser_client,
):
    signed_up(new_client(), "brand2")
    ok(manager.post(f"{BASE}/advertisers", json={"name": "다른", "handle": "brand2"}), 201)
    login = {"email": "brand2@example.com", "password": PASSWORD}
    ok(advertiser_client.post("/api/auth/login", json=login))
    assert advertiser_client.post(f"{SITE}/campaigns/{campaign_id}/end").status_code == 404
    assert ok(advertiser_client.get(f"{SITE}/campaigns"))["items"] == []


def test_summary_fills_every_day_and_compares_periods(site, campaign_id, engine):
    today = (utcnow() + timedelta(hours=9)).date()
    with Session(engine) as db:
        for ago, hour, served in ((0, 1, 5), (0, 2, 7), (6, 0, 3), (7, 0, 10)):
            day = today - timedelta(days=ago)
            db.add(
                AdDailyDelivery(
                    campaign_id=campaign_id, delivery_date=day, hour=hour, served=served, spend=1
                )
            )
        db.commit()
    data = ok(site.get(f"{SITE}/summary?days=7"))
    assert [row["served"] for row in data["daily"]] == [3, 0, 0, 0, 0, 0, 12]
    assert (data["served"], data["previous_served"]) == (15, 10)
    # 집계 전이면 0이 아니라 없음으로 준다.
    assert data["results"] is None
    assert "spend" not in str(data) and "budget" not in str(ok(site.get(f"{SITE}/campaigns")))
    assert ok(site.get(f"{SITE}/campaigns"))["items"][0]["served"] == 25


def test_replacing_ad_image_keeps_the_photo_of_the_post(manager, campaign_id, engine):  # noqa: F811
    """홍보 광고는 게시물 사진을 함께 쓴다. 소재 사진을 빼도 게시물 사진은 남아야 한다."""
    with Session(engine) as db:
        creative = db.scalar(select(AdCreative))
        campaign = db.get(AdCampaign, campaign_id)
        photo = MediaAsset(
            owner_id=campaign.created_by,
            post_id=creative.landing_post_id,
            kind="image",
            storage_key="posts/a.webp",
            mime_type="image/webp",
            byte_size=1,
            width=1,
            height=1,
            status="attached",
        )
        db.add(photo)
        db.flush()
        creative.media_id, creative_id, photo_id = photo.id, creative.id, photo.id
        db.commit()
    ok(manager.patch(f"{BASE}/ad-creatives/{creative_id}", json={"media_id": None}))
    with Session(engine) as db:
        assert db.get(MediaAsset, photo_id).status == "attached"


def test_local_tool_registers_and_reviews(new_client, engine):
    """관리자 화면에 광고주 등록과 심사가 생기기 전까지 로컬 시험에 쓰는 도구."""
    from tmi_admin.tools.seed_advertiser import prepare

    member = signed_up(new_client(), "shop1")
    with Session(engine) as db:
        with pytest.raises(ValueError):
            prepare(db, "nobody")
        assert prepare(db, "shop1") == 0
    post = ok(member.post("/api/posts", json={"title": "새 원두", "content": "본문"}), 201)["id"]
    ok(member.post(ADS, json=promotion(post)), 201)
    with Session(engine) as db:
        assert prepare(db, "shop1") == 1
        assert prepare(db, "shop1") == 0
    assert state(member, ADS) == "ready"


def test_review_queue_shows_what_the_reviewer_needs(brand, operator, post_id, campaign_id, site):  # noqa: F811
    queue = f"{BASE}/ad-creatives?review_status=pending"
    [item] = ok(operator.get(queue))["items"]
    assert (item["advertiser_name"], item["advertiser_handle"]) == ("브랜드", "brand1")
    assert (item["post_title"], item["days"], item["use_interest"]) == ("겨울 신메뉴", 7, False)
    assert ok(operator.get(f"{BASE}/queue-counts"))["ads"] == 1
    # 광고주가 먼저 끝낸 광고는 심사할 필요가 없다.
    ok(site.post(f"{SITE}/campaigns/{campaign_id}/end"))
    assert ok(operator.get(queue))["items"] == []
    assert ok(operator.get(f"{BASE}/queue-counts"))["ads"] == 0


def test_campaign_detail_shows_content_and_audience(site, brand, post_id):  # noqa: F811
    campaign = ok(brand.post(ADS, json=promotion(post_id, audience="interest")), 201)["id"]
    data = ok(site.get(f"{SITE}/campaigns/{campaign}"))
    assert (data["headline"], data["body"], data["post_id"]) == (
        "겨울 신메뉴",
        "따뜻한 라떼",
        post_id,
    )
    assert (data["state"], data["placement"], data["tags"]) == ("in_review", "feed", ["카페"])
    assert (len(data["daily"]), data["results"]) == (30, None)
    assert "budget" not in str(data) and "spend" not in str(data)
    assert site.get(f"{SITE}/campaigns/{campaign + 1}").status_code == 404


def test_report_counts_only_the_chosen_days(site, campaign_id, engine):
    today = (utcnow() + timedelta(hours=9)).date()
    with Session(engine) as db:
        for ago, served in ((0, 100), (1, 5), (2, 7), (3, 100)):
            day = today - timedelta(days=ago)
            db.add(
                AdDailyDelivery(
                    campaign_id=campaign_id, delivery_date=day, hour=1, served=served, spend=1
                )
            )
        db.commit()
    first = today - timedelta(days=2)
    data = ok(site.get(f"{SITE}/reports?from={first}&to={today}"))
    assert [(row["id"], row["served"], row["results"]) for row in data["items"]] == [
        (campaign_id, 12, None)
    ]
    assert ok(site.get(f"{SITE}/reports?from=2026-01-01&to=2026-01-02"))["items"] == []
    for wrong in (f"from={today}&to={today}", "from=2026-01-01&to=2026-06-01"):
        assert site.get(f"{SITE}/reports?{wrong}").status_code == 422


def test_forced_stop_cannot_be_undone_by_the_advertiser(  # noqa: F811
    site,
    operator,  # noqa: F811
    campaign_id,
    engine,
):
    judge(operator, engine, "approved")
    ok(site.post(f"{SITE}/campaigns/{campaign_id}/start"))
    judge(operator, engine, "suspended", "비정상 클릭 확인")
    row = ok(site.get(f"{SITE}/campaigns"))["items"][0]
    assert (row["state"], row["review_note"]) == ("suspended", "비정상 클릭 확인")
    for step in ("start", "pause", "resume"):
        assert site.post(f"{SITE}/campaigns/{campaign_id}/{step}").status_code == 409


def test_suspended_advertiser_is_told_why(site, manager, advertiser):  # noqa: F811
    ok(manager.patch(f"{BASE}/advertisers/{advertiser}", json={"status": "suspended"}))
    refused = site.get(f"{SITE}/campaigns")
    assert (refused.status_code, refused.json()["code"]) == (403, "ADVERTISER_SUSPENDED")


def test_manager_sees_whose_campaign_it_is(manager, campaign_id):  # noqa: F811
    [row] = ok(manager.get(f"{BASE}/ad-campaigns"))["items"]
    assert (row["advertiser_name"], row["advertiser_handle"]) == ("브랜드", "brand1")
    detail = ok(manager.get(f"{BASE}/ad-campaigns/{campaign_id}"))
    assert detail["groups"][0]["creatives"][0]["post_title"] == "겨울 신메뉴"
