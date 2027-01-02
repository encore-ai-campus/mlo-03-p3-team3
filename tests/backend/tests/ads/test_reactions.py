"""광고의 좋아요·댓글·저장 (#343). 게시물이 없는 광고는 피드에 안 보이는 광고용 글에 모은다."""

import pytest
from sqlalchemy import select, update
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from tests.ads.test_serving import ads, ads_on, brand, make_ad  # noqa: F401
from tmi_sns.modules.ads import serving
from tmi_sns.modules.ads.models import AdCampaign, AdCreative, Advertiser
from tmi_sns.modules.posts.models import MediaAsset, Post


def react(api, post_id: int) -> None:
    assert api.put(f"/api/posts/{post_id}/like").status_code == 204
    assert api.put(f"/api/posts/{post_id}/bookmark").status_code == 204
    made = api.post(f"/api/posts/{post_id}/comments", json={"content": "궁금해요"})
    assert made.status_code == 201, made.text


@pytest.mark.parametrize("landing", ["profile", "url"])
def test_ad_without_a_post_keeps_reactions(auth_client, make_ad, engine, landing):  # noqa: F811
    creative = make_ad(cap=9)
    if landing == "url":
        with Session(engine) as db:
            values = {"landing_type": "url", "landing_url": "https://example.com"}
            db.execute(update(AdCreative).where(AdCreative.id == creative).values(**values))
            db.commit()
        serving.candidate_cache.clear()
    [slot] = ads(auth_client)
    post = slot["post"]
    assert post == {
        "id": post["id"],
        "like_count": 0,
        "comment_count": 0,
        "liked_by_me": False,
        "bookmarked_by_me": False,
    }
    # 누르면 가는 곳은 그대로다.
    assert (slot["creative"]["landing"]["type"], slot["creative"]["landing"]["post_id"]) == (
        landing,
        None,
    )
    react(auth_client, post["id"])
    [again] = ads(auth_client)
    assert again["post"] == {
        "id": post["id"],
        "like_count": 1,
        "comment_count": 1,
        "liked_by_me": True,
        "bookmarked_by_me": True,
    }
    assert auth_client.put(f"/api/posts/{post['id']}/repost").status_code == 409
    detail = auth_client.get(f"/api/posts/{post['id']}").json()
    assert (detail["status"], detail["title"]) == ("ad", "겨울 공모전")


def test_post_ad_uses_the_reactions_of_its_post(auth_client, make_ad, engine):  # noqa: F811
    with Session(engine) as db:
        post_id = db.scalar(select(Post.id).order_by(Post.id).limit(1))
    make_ad(landing_type="post", landing_post_id=post_id, cap=9)
    react(auth_client, post_id)
    [slot] = ads(auth_client)
    assert (slot["post"]["id"], slot["post"]["like_count"]) == (post_id, 1)


def test_ad_post_is_only_in_bookmarks(auth_client, brand, make_ad):  # noqa: F811
    make_ad(cap=9)
    post_id = ads(auth_client)[0]["post"]["id"]
    react(auth_client, post_id)
    lists = ["/api/feed", "/api/posts", "/api/users/brand1/posts"]
    for api in (auth_client, brand):
        for path in lists:
            items = api.get(path, params={"limit": 50}).json()["items"]
            assert items and post_id not in [item["id"] for item in items]
    [saved] = auth_client.get("/api/me/bookmarks").json()["items"]
    assert (saved["id"], saved["status"]) == (post_id, "ad")


def test_owner_cannot_edit_or_delete_the_ad_post(auth_client, brand, make_ad):  # noqa: F811
    make_ad()
    path = f"/api/posts/{ads(auth_client)[0]['post']['id']}"
    assert brand.patch(path, json={"title": "바꿈"}).status_code == 409
    assert brand.delete(path).status_code == 409


@pytest.mark.parametrize("stop", ["creative", "campaign", "advertiser"])
def test_stopped_ad_cannot_be_opened(auth_client, make_ad, engine, stop):  # noqa: F811
    creative = make_ad()
    post_id = ads(auth_client)[0]["post"]["id"]
    react(auth_client, post_id)
    with Session(engine) as db:
        if stop == "creative":
            db.get(AdCreative, creative).review_status = "suspended"
        elif stop == "campaign":
            db.scalar(select(AdCampaign)).suspended_at = serving.utcnow()
        else:
            db.scalar(select(Advertiser)).status = "suspended"
        db.commit()
    assert auth_client.get(f"/api/posts/{post_id}").status_code == 404
    assert auth_client.put(f"/api/posts/{post_id}/like").status_code == 404
    assert auth_client.get(f"/api/posts/{post_id}/comments").status_code == 404
    assert auth_client.get("/api/me/bookmarks").json()["items"] == []


def test_ad_post_follows_the_approved_text_and_photo(auth_client, make_ad, engine):  # noqa: F811
    creative = make_ad(cap=9)
    post_id = ads(auth_client)[0]["post"]["id"]
    with Session(engine) as db:
        row = db.get(AdCreative, creative)
        owner = db.get(Post, post_id).author_id
        photo = MediaAsset(
            owner_id=owner,
            kind="image",
            storage_key="2026/12/ad.webp",
            mime_type="image/webp",
            byte_size=1,
            width=10,
            height=10,
            status="attached",
        )
        db.add(photo)
        db.flush()
        row.headline, row.body, row.media_id = "봄 공모전", "새 내용", photo.id
        db.commit()
    serving.candidate_cache.clear()
    assert ads(auth_client)[0]["post"]["id"] == post_id
    detail = auth_client.get(f"/api/posts/{post_id}").json()
    assert (detail["title"], detail["content"]) == ("봄 공모전", "새 내용")
    assert len(detail["media"]) == 1
    auth_client.put(f"/api/posts/{post_id}/bookmark")
    [saved] = auth_client.get("/api/me/bookmarks").json()["items"]
    assert saved["thumbnail_url"]


def test_ad_is_shown_even_when_its_post_cannot_be_made(auth_client, make_ad, monkeypatch):  # noqa: F811
    make_ad()

    def broken(*_):
        raise OperationalError("INSERT", {}, Exception("CONSTRAINT ck_posts_1 failed"))

    monkeypatch.setattr(serving, "_ad_post", broken)
    [slot] = ads(auth_client)
    assert slot["post"] is None
