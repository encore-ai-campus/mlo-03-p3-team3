from datetime import timedelta
from importlib import import_module

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from tests.helpers import PASSWORD
from tmi_admin.main import app as admin_app
from tmi_advertiser.main import app as advertiser_app
from tmi_sns.db.base import utcnow
from tmi_sns.main import app as sns_app
from tmi_sns.modules.accounts.models import User
from tmi_sns.modules.ads.models import AdCampaign, Advertiser

APPS = {"sns": sns_app, "admin": admin_app, "advertiser": advertiser_app}
BOUNDARIES = {
    "sns": ("/api/feed", "/api/auth/signup", "/api/posts"),
    "admin": ("/api/admin/access", "/api/admin/advertisers"),
    "advertiser": ("/api/advertiser/campaigns",),
}


@pytest.mark.parametrize("surface", APPS)
def test_service_entry_point_only_exposes_its_routes(surface):
    service = APPS[surface]
    routes = set(service.openapi()["paths"])
    with TestClient(service) as client:
        assert client.get("/api/health").status_code == 200
        for owner, paths in BOUNDARIES.items():
            for path in paths:
                assert (path in routes) == (owner == surface)
                if owner != surface:
                    assert client.get(path).status_code == 404
    assert {"/api/auth/login", "/api/auth/logout", "/api/auth/me"} <= routes


def login(client, handle):
    response = client.post(
        "/api/auth/login", json={"email": f"{handle}@example.com", "password": PASSWORD}
    )
    assert response.status_code == 200
    return response.json()


def test_advertiser_campaigns_require_account_and_only_show_its_rows(
    auth_client, other_client, advertiser_client, engine
):
    client = advertiser_client
    assert client.get("/api/advertiser/campaigns").status_code == 401
    client.cookies.update(auth_client.cookies)
    assert client.get("/api/advertiser/campaigns").status_code == 401
    login(client, "tester1")
    assert client.get("/api/advertiser/campaigns").status_code == 403

    with Session(engine) as db:
        for handle, name in (("tester1", "첫 번째"), ("tester2", "두 번째")):
            owner = db.scalar(select(User).where(User.handle == handle))
            account = Advertiser(
                name=name, profile_user_id=owner.id, status="active", created_by=owner.id
            )
            db.add(account)
            db.flush()
            now = utcnow()
            db.add(
                AdCampaign(
                    advertiser_id=account.id,
                    name=f"{name} 캠페인",
                    objective="engagement",
                    bid_type="cpc",
                    bid_amount=1,
                    daily_budget=10,
                    total_budget=10,
                    starts_at=now,
                    ends_at=now + timedelta(days=1),
                    status="draft",
                    created_by=owner.id,
                )
            )
        db.commit()

    result = client.get("/api/advertiser/campaigns")
    assert result.status_code == 200
    assert [item["name"] for item in result.json()["items"]] == ["첫 번째 캠페인"]
    assert client.post("/api/auth/logout").status_code == 204
    assert client.get("/api/auth/me").status_code == 401
    assert auth_client.get("/api/auth/me").status_code == 200
    login(client, "tester2")
    result = client.get("/api/advertiser/campaigns")
    assert result.status_code == 200
    assert [item["name"] for item in result.json()["items"]] == ["두 번째 캠페인"]


@pytest.mark.parametrize("surface", APPS)
def test_local_media_is_served_by_every_service(surface, tmp_path, monkeypatch):
    """로컬에는 Nginx가 없어 세 서비스가 같은 사진 폴더를 직접 제공한다."""
    main = import_module(f"tmi_{surface}.main")
    (tmp_path / "photo.txt").write_text("사진")
    monkeypatch.setattr(main.settings, "media_root", str(tmp_path))
    monkeypatch.setattr(main.settings, "media_serve_local", True)
    assert TestClient(main.create_app()).get("/media/photo.txt").text == "사진"
