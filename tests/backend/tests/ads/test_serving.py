"""피드 광고 (#224, 사용자 API §6)."""

from datetime import timedelta

import pytest
from sqlalchemy import event, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from tests.helpers import set_user, signed_up
from tmi_sns.core.config import settings
from tmi_sns.db.base import utcnow
from tmi_sns.modules.accounts.models import User
from tmi_sns.modules.ads import serving, token
from tmi_sns.modules.ads.models import (
    AdAccount,
    AdCampaign,
    AdCreative,
    AdDailyDelivery,
    AdGroup,
    AdGroupTarget,
    AdUserFrequency,
    Advertiser,
)
from tmi_sns.modules.events.payloads import AdServedPayload
from tmi_sns.modules.posts.models import Hashtag, Post
from tmi_sns.modules.search.models import SearchKeyword


@pytest.fixture(autouse=True)
def ads_on(monkeypatch):
    monkeypatch.setattr(settings, "impression_signing_key", "k" * 32)
    monkeypatch.setattr(
        settings, "ad_like_ratio_percent", 0
    )  # 새 규칙은 test_favorites.py에서 본다.
    serving.candidate_cache.clear()
    yield
    serving.candidate_cache.clear()


def add_posts(engine, handle: str, count: int = 12) -> None:
    """글쓰기 횟수 제한에 걸리지 않게 DB에 바로 넣는다."""
    with Session(engine) as db:
        owner = db.scalar(select(User.id).where(User.handle == handle))
        db.add_all(Post(author_id=owner, title=f"글 {n}", content="본문") for n in range(count))
        db.commit()


@pytest.fixture
def brand(new_client, engine):
    """광고주 계정 brand1. 피드에 글 12개가 있다."""
    api = signed_up(new_client(), "brand1")
    add_posts(engine, "brand1")
    return api


@pytest.fixture
def make_ad(engine, brand):
    def make(*, tag: str | None = None, targets=(), **values) -> int:
        now = utcnow()
        given = {
            "daily_budget": 24_000,
            "total_budget": 100_000,
            "starts_at": now - timedelta(days=1),
            "ends_at": now + timedelta(days=1),
            "campaign_status": "active",
            "group_status": "active",
            "advertiser_status": "active",
            "review_status": "approved",
            "placement": "feed",
            "cap": 3,
            "bid_type": "cpm",
            "bid_amount": 1000,
            "landing_type": "profile",
            "landing_post_id": None,
            "balance": 1_000_000,
        } | values
        with Session(engine) as db:
            owner = db.scalar(select(User.id).where(User.handle == "brand1"))
            advertiser = db.scalar(select(Advertiser).where(Advertiser.profile_user_id == owner))
            if advertiser is None:
                advertiser = Advertiser(
                    name="브랜드",
                    profile_user_id=owner,
                    created_by=owner,
                    status=given["advertiser_status"],
                )
                db.add(advertiser)
                db.flush()
                db.add(AdAccount(advertiser_id=advertiser.id, balance=given["balance"]))
            advertiser.status = given["advertiser_status"]
            db.flush()
            campaign = AdCampaign(
                advertiser_id=advertiser.id,
                name="캠페인",
                objective="traffic",
                bid_type=given["bid_type"],
                bid_amount=given["bid_amount"],
                daily_budget=given["daily_budget"],
                total_budget=given["total_budget"],
                starts_at=given["starts_at"],
                ends_at=given["ends_at"],
                status=given["campaign_status"],
                review_status="approved",
                created_by=owner,
            )
            db.add(campaign)
            db.flush()
            group = AdGroup(
                campaign_id=campaign.id,
                placement=given["placement"],
                frequency_cap_daily=given["cap"],
                use_interest=tag is not None,
                status=given["group_status"],
            )
            db.add(group)
            db.flush()
            if tag is not None:
                tag_id = db.scalar(select(Hashtag.id).where(Hashtag.name == tag))
                db.add(AdGroupTarget(ad_group_id=group.id, target_type="tag", target_ref=tag_id))
            for kind, ref in targets:
                db.add(AdGroupTarget(ad_group_id=group.id, target_type=kind, target_ref=ref))
            creative = AdCreative(
                ad_group_id=group.id,
                headline="겨울 공모전",
                body="참여해 보세요",
                landing_type=given["landing_type"],
                landing_post_id=given["landing_post_id"],
                review_status=given["review_status"],
            )
            db.add(creative)
            db.commit()
            creative_id = creative.id
        serving.candidate_cache.clear()
        return creative_id

    return make


def ads(api, **params) -> list[dict]:
    response = api.get("/api/feed", params={"ads": True} | params)
    assert response.status_code == 200, response.text
    return response.json()["ads"]


def rows(engine, model) -> list:
    with Session(engine) as db:
        return list(db.scalars(select(model)))


def search_result(api, **params):
    response = api.get("/api/search", params={"q": "본문", "ads": True} | params)
    assert response.status_code == 200, response.text
    return response.json()


def search_target(engine, make_ad, kind="keyword", status="approved", **params):
    with Session(engine) as db:
        target = (
            SearchKeyword(normalized="본문", review_status=status)
            if kind == "keyword"
            else Hashtag(name="본문", display_name="본문", review_status=status)
        )
        db.add(target)
        db.commit()
        ref = target.id
    return make_ad(placement="search", targets=[(kind, ref)], **params)


def test_search_is_opt_in_and_keeps_organic_results(auth_client, make_ad, engine, clock):
    creative = search_target(engine, make_ad, cap=1)
    before = auth_client.get("/api/search", params={"q": "본문"}).json()
    assert before["ads"] == [] and not rows(engine, AdDailyDelivery)
    assert not ads(auth_client)
    result = search_result(auth_client)
    assert result["sections"] == before["sections"] and result["counts"] == before["counts"]
    (slot,) = result["ads"]
    assert slot["slot_index"] == 1 and slot["creative"]["id"] == creative
    why = auth_client.get("/api/ads/why", params={"token": slot["impression_token"]})
    assert why.json()["reason"] == "context"
    # 30분 안에 다시 찾으면 같은 광고가 다시 실리므로, 하루 횟수를 확인하려면 시각을 넘긴다(#224).
    clock[0] += serving.RECOUNT_AFTER
    assert not search_result(auth_client)["ads"]
    assert sum(row.served for row in rows(engine, AdDailyDelivery)) == 1


def test_search_tag_never_mixes_with_feed(client, engine, make_ad):
    make_ad()
    creative = search_target(engine, make_ad, "tag")
    assert search_result(client, scope="posts")["ads"][0]["creative"]["id"] == creative


def test_search_only_one_context_ad(auth_client, engine, make_ad, monkeypatch):
    search_target(engine, make_ad)
    search_target(engine, make_ad, "tag")
    set_user(engine, "tester1", personalized_ads=False)
    sent = []
    monkeypatch.setattr(serving, "log_event", lambda *args, **kwargs: sent.append(args[3]))
    (slot,) = search_result(auth_client, q="  본문  ")["ads"]
    (payload,) = sent
    assert payload["creative_id"] == slot["creative"]["id"]
    assert payload["placement"] == "search" and payload["match_reason"] == "context"
    assert not payload["is_personalized"] and "본문" not in str(payload)
    AdServedPayload.model_validate(payload)


def test_search_no_delivery_outside_first_post_page(client, engine, make_ad):
    search_target(engine, make_ad)
    first = search_result(client, scope="posts", limit=2, ads=False)
    assert first["next_cursor"]
    assert not search_result(client, scope="posts", limit=2, cursor=first["next_cursor"])["ads"]
    for scope in ("tags", "users"):
        assert not search_result(client, scope=scope)["ads"]
    assert not search_result(client, q="본")["ads"]
    assert not search_result(client, q="검색결과없음")["ads"]
    assert not rows(engine, AdDailyDelivery)


@pytest.mark.parametrize("status", ["pending", "rejected"])
def test_search_ignores_unapproved_context(client, engine, make_ad, status):
    search_target(engine, make_ad, status=status)
    assert not search_result(client)["ads"]


@pytest.mark.parametrize(
    "options",
    [{"bid_type": "cpc", "balance": 10, "bid_amount": 100}, {"review_status": "pending"}],
)
def test_search_requires_credit_and_approval(client, engine, make_ad, options):
    search_target(engine, make_ad, **options)
    assert not search_result(client)["ads"]
    assert not rows(engine, AdDailyDelivery)


def test_search_budget_and_missing_key(client, engine, make_ad, monkeypatch):
    search_target(engine, make_ad, bid_amount=1000, total_budget=1)
    with monkeypatch.context() as patch:
        patch.setattr(settings, "impression_signing_key", "")
        assert not search_result(client)["ads"]
    assert len(search_result(client)["ads"]) == 1
    assert not search_result(client)["ads"]
    assert sum(row.spend for row in rows(engine, AdDailyDelivery)) == 1


def test_search_safety_and_failure(auth_client, other_client, engine, make_ad, monkeypatch):
    creative = search_target(engine, make_ad)
    assert auth_client.put(f"/api/ads/{creative}/hide").status_code == 204
    assert not search_result(auth_client)["ads"]
    first = search_result(other_client, ads=False)["sections"]["posts"][0]
    report = {"target_type": "post", "target_id": first["id"], "reason_code": "spam"}
    assert auth_client.post("/api/reports", json=report).status_code == 201
    assert not search_result(other_client)["ads"]

    def fail(*args):
        raise OperationalError("test", {}, Exception())

    monkeypatch.setattr(serving, "_matching_groups", fail)
    result = search_result(other_client)
    assert not result["ads"] and result["sections"]["posts"]


def test_feed_has_one_ad_and_same_items(auth_client, make_ad, engine):
    before = auth_client.get("/api/feed").json()
    assert before["ads"] == []
    creative_id = make_ad()

    page = auth_client.get("/api/feed?ads=true").json()
    assert page["items"] == before["items"] and page["next_cursor"] == before["next_cursor"]
    [slot] = page["ads"]
    assert slot["slot_index"] == 3 and slot["label"] == "광고"
    assert slot["creative"] == {
        "id": creative_id,
        "headline": "겨울 공모전",
        "body": "참여해 보세요",
        "image_url": None,
        "landing": {
            "type": "profile",
            "handle": "brand1",
            "avatar_url": None,
            "post_id": None,
            "url": None,
            "link_type": None,
        },
    }
    [delivery] = rows(engine, AdDailyDelivery)
    assert (delivery.served, delivery.spend) == (1, 1)
    assert [row.served for row in rows(engine, AdUserFrequency)] == [1]


@pytest.mark.parametrize("tab", ["latest", "recommended"])
def test_guest_sees_untargeted_ad_without_frequency(client, make_ad, engine, tab):
    make_ad()
    assert len(ads(client, tab=tab)) == 1
    assert rows(engine, AdUserFrequency) == []


def test_ads_are_off_without_key(auth_client, make_ad, monkeypatch, engine):
    make_ad()
    monkeypatch.setattr(settings, "impression_signing_key", "")
    assert ads(auth_client) == []
    assert rows(engine, AdDailyDelivery) == []


@pytest.mark.parametrize(
    "values",
    [
        {"review_status": "pending"},
        {"review_status": "rejected"},
        {"review_status": "suspended"},
        {"campaign_status": "paused"},
        {"campaign_status": "review"},
        {"group_status": "paused"},
        {"advertiser_status": "suspended"},
        {"placement": "search"},
        {"starts_at": utcnow() + timedelta(hours=1)},
        {"ends_at": utcnow() - timedelta(hours=1)},
        {"cap": 0},
        {"total_budget": 0},
        {"daily_budget": 0},
        {"landing_type": "post"},
        {"targets": [("keyword", 1)]},
        {"targets": [("segment", None)]},
    ],
)
def test_ad_that_must_not_run(auth_client, client, make_ad, values):
    make_ad(**values)
    assert ads(auth_client) == [] and ads(client) == []


def test_short_page_has_no_ad(auth_client, make_ad):
    make_ad()
    assert ads(auth_client, limit=4) == []
    assert len(ads(auth_client, limit=5)) == 1


@pytest.fixture
def clock(monkeypatch):
    """serving이 보는 지금. 30분 재노출 기준을 넘기려고 앞으로 돌린다."""
    # 앞으로 돌리다 KST 자정을 넘으면 하루 횟수가 다시 0이 되므로 밤에는 세 시간 앞에서 시작한다.
    start = utcnow()
    now = [start - timedelta(hours=3) if (start + serving.KST).hour >= 21 else start]
    monkeypatch.setattr(serving, "utcnow", lambda: now[0])
    return now


def test_daily_frequency_stops_ad_and_next_campaign_takes_over(auth_client, make_ad, engine, clock):
    first = make_ad(cap=2)
    shown = []
    for _ in range(3):
        shown.append(len(ads(auth_client)))
        clock[0] += serving.RECOUNT_AFTER
    assert shown == [1, 1, 0]
    second = make_ad(cap=1)
    assert ads(auth_client)[0]["creative"]["id"] == second != first
    clock[0] += serving.RECOUNT_AFTER
    assert ads(auth_client) == []
    assert sum(row.served for row in rows(engine, AdDailyDelivery)) == 3


def test_refresh_within_30_minutes_does_not_use_daily_turn(auth_client, make_ad, engine, clock):
    """새로 고침만으로 하루 횟수를 다 쓰지 않는다(#224)."""
    make_ad(cap=2)
    start = clock[0]
    assert [len(ads(auth_client)) for _ in range(5)] == [1] * 5
    [row] = rows(engine, AdUserFrequency)
    assert (row.served, row.last_counted_at) == (1, start)
    # 30분이 지나면 다시 센다.
    clock[0] = start + serving.RECOUNT_AFTER
    assert len(ads(auth_client)) == 1
    assert [row.served for row in rows(engine, AdUserFrequency)] == [2]
    # 횟수를 다 썼어도 방금 센 광고는 30분 동안 계속 나온다.
    clock[0] += timedelta(minutes=29)
    assert len(ads(auth_client)) == 1
    assert [row.served for row in rows(engine, AdUserFrequency)] == [2]
    clock[0] += timedelta(minutes=1)
    assert ads(auth_client) == []
    # 회원의 하루 횟수와 달리 시간별 송출 수는 실린 만큼 센다.
    assert sum(row.served for row in rows(engine, AdDailyDelivery)) == 7


def test_frequency_row_without_time_counts_again(auth_client, make_ad, engine, clock):
    """열을 더하기 전에 센 행은 시각이 비어 있고, 30분이 지난 것으로 본다."""
    make_ad(cap=2)
    ads(auth_client)
    with Session(engine) as db:
        db.scalar(select(AdUserFrequency)).last_counted_at = None
        db.commit()
    assert len(ads(auth_client)) == 1
    [row] = rows(engine, AdUserFrequency)
    assert (row.served, row.last_counted_at) == (2, clock[0])


def test_total_budget_stops_ad(client, make_ad, engine):
    make_ad(bid_amount=2000, total_budget=4)
    assert [len(ads(client)) for _ in range(3)] == [1, 1, 0]
    assert sum(row.spend for row in rows(engine, AdDailyDelivery)) == 4


def test_daily_budget_is_spread_over_hours(client, make_ad, monkeypatch):
    # 한국 시간 00시대에는 하루 예산의 1/24만 쓴다.
    midnight = utcnow().replace(hour=15, minute=10)
    monkeypatch.setattr(serving, "utcnow", lambda: midnight)
    window = {"starts_at": midnight - timedelta(days=1), "ends_at": midnight + timedelta(days=1)}
    make_ad(bid_amount=1000, daily_budget=48, **window)
    assert [len(ads(client)) for _ in range(3)] == [1, 1, 0]
    monkeypatch.setattr(serving, "utcnow", lambda: midnight + timedelta(hours=1))
    assert len(ads(client)) == 1


def test_campaign_behind_its_budget_comes_first_more_often(client, make_ad, engine):
    # 둘 다 예산 안이다. 앞의 것은 오늘 이미 많이 나갔고, 비회원이라 하루 횟수는 세지 않는다.
    ahead, behind = (make_ad(daily_budget=10_000_000, total_budget=100_000_000) for _ in range(2))
    today = (utcnow() + serving.KST).date()
    with Session(engine) as db:
        campaign = db.scalar(
            select(AdGroup.campaign_id)
            .join(AdCreative, AdCreative.ad_group_id == AdGroup.id)
            .where(AdCreative.id == ahead)
        )
        db.add(
            AdDailyDelivery(
                campaign_id=campaign, delivery_date=today, hour=0, served=300_000, spend=300_000
            )
        )
        db.commit()
    first = [ads(client)[0]["creative"]["id"] for _ in range(60)]
    assert first.count(behind) > 40 and ahead in first  # 무작위면 30번쯤이고, 앞선 것도 가끔 나온다


def test_order_follows_budget_for_both_bid_types():
    def one(number, kind, bid, budget):
        values = dict.fromkeys(serving.Candidate._fields) | {
            "creative_id": number, "campaign_id": number, "bid_type": kind, "bid_amount": bid,
            "daily_budget": budget,
        }  # fmt: skip
        return serving.Candidate(**values)

    def first(items, served):
        return sum(serving._behind_first(items[:], served)[0].campaign_id == 1 for _ in range(400))

    # 예산이 두 배면 두 배 나간 것이 계획대로다
    even = [one(1, "cpm", 1000, 20_000), one(2, "cpm", 1000, 10_000)]
    assert 140 < first(even, {1: 2_000, 2: 1_000}) < 260
    assert first(even, {1: 1_000, 2: 5_000}) > 280
    clicks = [one(1, "cpc", 500, 10_000), one(2, "cpc", 500, 10_000)]
    assert first(clicks, {1: 200, 2: 2_000}) > 280
    assert 140 < first(clicks, {}) < 260  # 아직 나간 것이 없으면 전처럼 무작위다


def test_cpc_ad_does_not_spend_on_serving(client, make_ad, engine):
    make_ad(bid_type="cpc", bid_amount=500)
    ads(client)
    [delivery] = rows(engine, AdDailyDelivery)
    assert (delivery.served, delivery.spend) == (1, 0)


def test_blocked_or_own_advertiser_is_excluded(auth_client, brand, make_ad, other_client, engine):
    add_posts(engine, "tester2")
    make_ad()
    assert ads(brand) == []
    assert len(ads(auth_client)) == 1
    auth_client.put("/api/users/brand1/block")
    assert ads(auth_client) == []


def test_suspended_owner_is_excluded(client, make_ad, engine):
    make_ad()
    set_user(engine, "brand1", status="suspended")
    serving.candidate_cache.clear()
    assert ads(client) == []


def test_every_five_posts_have_an_ad_from_a_different_campaign(auth_client, make_ad, engine):
    add_posts(engine, "brand1", 40)
    made = {make_ad() for _ in range(5)}
    page = auth_client.get("/api/feed?ads=true").json()
    assert len(page["items"]) == 20
    # 첫 쪽의 마지막 광고 뒤에 글 3개, 다음 쪽의 첫 광고 앞에 글 2개가 있어 간격이 늘 5개다.
    assert [slot["slot_index"] for slot in page["ads"]] == [3, 8, 13, 18]
    shown = {slot["creative"]["id"] for slot in page["ads"]}
    assert len(shown) == 4 and shown < made
    assert sum(row.served for row in rows(engine, AdDailyDelivery)) == 4
    assert sum(row.served for row in rows(engine, AdUserFrequency)) == 4
    assert [slot["slot_index"] for slot in ads(auth_client, limit=19)] == [3, 8, 13]


def test_next_page_starts_with_ads_not_seen_in_30_minutes(auth_client, make_ad, engine, clock):
    """광고가 넉넉하면 쪽을 넘겨도 방금 본 광고가 이어지지 않는다."""
    add_posts(engine, "brand1", 40)
    made = {make_ad() for _ in range(8)}
    page = auth_client.get("/api/feed?ads=true").json()
    first = {slot["creative"]["id"] for slot in page["ads"]}
    more = {slot["creative"]["id"] for slot in ads(auth_client, cursor=page["next_cursor"])}
    assert len(first) == len(more) == 4 and first | more == made
    # 모두 한 번씩 봤으면 자리를 비우지 않고 다시 낸다.
    assert len(ads(auth_client)) == 4


def test_recent_matching_ad_goes_behind_ads_not_seen_yet(
    auth_client, other_client, make_ad, engine, clock
):
    body = {"title": "사진", "content": "본문", "tags": ["사진"]}
    photo = other_client.post("/api/posts", json=body).json()["id"]
    auth_client.put(f"/api/posts/{photo}/like")
    matching = make_ad(tag="사진")
    assert [slot["creative"]["id"] for slot in ads(auth_client, limit=5)] == [matching]
    everyone = make_ad()
    assert [slot["creative"]["id"] for slot in ads(auth_client, limit=5)] == [everyone]
    # 30분이 지나면 관심에 맞는 광고가 다시 먼저다.
    clock[0] += serving.RECOUNT_AFTER
    assert [slot["creative"]["id"] for slot in ads(auth_client, limit=5)] == [matching]


def test_one_campaign_is_not_repeated_on_a_page(auth_client, make_ad, engine):
    add_posts(engine, "brand1", 40)
    make_ad()
    assert [slot["slot_index"] for slot in ads(auth_client)] == [3]


def test_new_member_sees_ads_and_matching_ones_come_first(
    auth_client, other_client, make_ad, engine
):
    add_posts(engine, "brand1", 40)
    body = {"title": "사진", "content": "본문", "tags": ["사진"]}
    photo = other_client.post("/api/posts", json=body).json()["id"]
    other_client.post("/api/posts", json=body | {"tags": ["커피"]})
    matching, other = make_ad(tag="사진", cap=9), make_ad(tag="커피", cap=9)
    everyone = make_ad(cap=9)

    # 아무 활동이 없으면 모두에게 내는 광고가 먼저, 관심 태그 광고가 그다음이다.
    first, second, _ = ads(auth_client)
    assert first["creative"]["id"] == everyone and second["creative"]["id"] in {matching, other}
    reason = auth_client.get("/api/ads/why", params={"token": second["impression_token"]}).json()
    assert reason["reason"] == "general" and reason["tag"] is None

    auth_client.put(f"/api/posts/{photo}/like")
    assert [slot["creative"]["id"] for slot in ads(auth_client)] == [matching, everyone, other]


def test_interest_ad_is_not_broadened_without_consent(
    auth_client, other_client, client, make_ad, engine
):
    body = {"title": "사진", "content": "본문", "tags": ["사진"]}
    created = other_client.post("/api/posts", json=body)
    assert created.status_code == 201, created.text
    make_ad(tag="사진")
    assert ads(client) == []

    auth_client.put(f"/api/posts/{created.json()['id']}/like")
    [slot] = ads(auth_client)
    reason = auth_client.get("/api/ads/why", params={"token": slot["impression_token"]}).json()
    assert reason["reason"] == "interest" and reason["tag"] == "사진"

    set_user(engine, "tester1", personalized_ads=False)
    assert ads(auth_client) == []


def test_ad_is_not_placed_beside_reported_post(auth_client, other_client, make_ad):
    make_ad()
    items = auth_client.get("/api/feed").json()["items"]
    report = {"target_type": "post", "target_id": items[2]["id"], "reason_code": "spam"}
    assert other_client.post("/api/reports", json=report).status_code == 201
    assert ads(auth_client, limit=5) == []


def test_only_the_slot_beside_a_reported_post_is_left_out(
    auth_client, other_client, make_ad, engine
):
    add_posts(engine, "brand1", 40)
    make_ad()
    make_ad()
    items = auth_client.get("/api/feed").json()["items"]
    report = {"target_type": "post", "target_id": items[2]["id"], "reason_code": "spam"}
    assert other_client.post("/api/reports", json=report).status_code == 201
    assert [slot["slot_index"] for slot in ads(auth_client)] == [8, 13]


def test_post_landing_must_be_visible_and_owned(client, brand, other_client, make_ad, engine):
    mine = client.get("/api/feed").json()["items"][0]["id"]
    make_ad(landing_type="post", landing_post_id=mine)
    assert ads(client)[0]["creative"]["landing"] == {
        "type": "post",
        "handle": "brand1",
        "avatar_url": None,
        "post_id": mine,
        "url": None,
        "link_type": None,
    }
    with Session(engine) as db:
        db.get(Post, mine).status = "hidden"
        db.commit()
    serving.candidate_cache.clear()
    assert ads(client) == []

    foreign = other_client.post("/api/posts", json={"title": "남의 글", "content": "본문"}).json()
    make_ad(landing_type="post", landing_post_id=foreign["id"])
    assert ads(client) == []


def test_hide_is_idempotent_and_only_for_me(auth_client, other_client, client, make_ad):
    creative_id = make_ad()
    path = f"/api/ads/{creative_id}/hide"
    assert client.put(path).status_code == 401
    assert [auth_client.put(path).status_code for _ in range(2)] == [204, 204]
    assert ads(auth_client) == [] and len(ads(other_client)) == 1
    assert auth_client.put("/api/ads/999/hide").status_code == 404


def test_unhide_shows_the_ad_again_only_for_me(auth_client, other_client, client, make_ad):
    path = f"/api/ads/{make_ad()}/hide"
    for api in (auth_client, other_client):
        api.put(path)
    assert client.delete(path).status_code == 401
    assert [auth_client.delete(path).status_code for _ in range(2)] == [204, 204]
    assert len(ads(auth_client)) == 1 and ads(other_client) == []


def test_why_accepts_only_own_valid_token(auth_client, other_client, client, make_ad, monkeypatch):
    make_ad()
    good = ads(auth_client)[0]["impression_token"]
    guest = ads(client)[0]["impression_token"]

    def ask(api, value):
        return api.get("/api/ads/why", params={"token": value})

    assert ask(auth_client, good).json()["reason"] == "general"
    assert ask(client, good).status_code == 401
    head, payload, signature = good.split(".")
    forged = [
        guest,
        f"{head}.{payload}.{'A' * len(signature)}",
        f"{head}.{payload[:-2]}AA.{signature}",
        f"v2.{payload}.{signature}",
        "없는.토큰",
    ]
    for value in forged:
        response = ask(auth_client, value)
        assert (response.status_code, response.json()["code"]) == (422, "INVALID_AD_TOKEN")
    assert ask(other_client, good).status_code == 422

    later = token.time.time() + token.TTL_SECONDS + 1
    monkeypatch.setattr(token.time, "time", lambda: later)
    assert ask(auth_client, good).status_code == 422


def test_feed_survives_ad_failure(auth_client, make_ad, monkeypatch, engine):
    make_ad()

    def broken(*args):
        raise OperationalError("UPDATE", {}, Exception("잠금 실패"))

    monkeypatch.setattr(serving, "_count_delivery", broken)
    page = auth_client.get("/api/feed?ads=true").json()
    assert len(page["items"]) == 12 and page["ads"] == []
    # 노출하지 않았으므로 회원의 하루 횟수도 쓰지 않는다.
    assert rows(engine, AdUserFrequency) == []


def test_no_extra_queries_when_nothing_is_running(client, brand, engine, monkeypatch):
    counted: list[str] = []
    event.listen(engine, "before_cursor_execute", lambda *a: counted.append(a[2]))
    client.get("/api/feed?ads=true")  # 광고 목록을 읽어 보관한다
    counted.clear()
    client.get("/api/feed?ads=true")
    with_ads = len(counted)
    monkeypatch.setattr(settings, "impression_signing_key", "")
    counted.clear()
    client.get("/api/feed?ads=true")
    assert with_ads == len(counted)


def test_screen_without_ad_cards_does_not_spend(auth_client, make_ad, engine):
    """탐색처럼 광고를 그리지 않는 화면은 노출로 세지 않는다."""
    make_ad()
    assert auth_client.get("/api/feed", params={"tab": "recommended"}).json()["ads"] == []
    with Session(engine) as db:
        assert db.scalars(select(AdDailyDelivery)).all() == []
        assert db.scalars(select(AdUserFrequency)).all() == []


def test_served_event_says_why_and_where(auth_client, other_client, make_ad, engine, monkeypatch):
    """성과 분석이 쓰는 이유와 자리. 맞춤형 광고를 껐는지도 내보낸 그때의 값으로 남긴다."""
    sent = []
    monkeypatch.setattr(serving, "log_event", lambda *args, **more: sent.append(args))
    body = {"title": "사진", "content": "본문", "tags": ["사진"]}
    post_id = other_client.post("/api/posts", json=body).json()["id"]
    make_ad(tag="사진", cap=9)
    auth_client.put(f"/api/posts/{post_id}/like")
    ads(auth_client)
    make_ad(cap=9)
    set_user(engine, "tester1", personalized_ads=False)
    ads(auth_client)

    names = ("match_reason", "is_personalized", "slot_index")
    payloads = [args[3] for args in sent if args[0] == "ad.served"]
    assert [tuple(payload[name] for name in names) for payload in payloads] == [
        ("interest", True, 3),
        ("general", False, 3),
    ]
    for payload in payloads:
        assert set(payload) == set(AdServedPayload.model_fields)
        AdServedPayload.model_validate(payload)
