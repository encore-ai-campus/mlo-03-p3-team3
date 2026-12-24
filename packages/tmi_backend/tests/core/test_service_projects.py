from datetime import timedelta
from pathlib import Path
from runpy import run_path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.base import utcnow
from app.db.session import get_db
from app.main import app
from app.modules.accounts.models import User
from app.modules.ads.models import AdCampaign, Advertiser

SERVICES = Path(__file__).resolve().parents[4] / "services"


def service_app(surface):
    return run_path(str(SERVICES / surface / "backend/main.py"))["app"]


@pytest.mark.parametrize(
    ("surface", "paths"),
    [
        ("sns", {"/api/posts", "/api/feed", "/api/auth/signup"}),
        ("admin", {"/api/admin/access", "/api/admin/advertisers"}),
        ("advertiser", {"/api/advertiser/campaigns"}),
    ],
)
def test_service_entry_point_only_exposes_its_routes(surface, paths):
    service = service_app(surface)
    with TestClient(service) as client:
        assert client.get("/api/health").status_code == 200
    routes = set(service.openapi()["paths"])
    assert paths <= routes
    assert {"/api/auth/login", "/api/auth/logout", "/api/auth/me"} <= routes
    if surface != "sns":
        assert not {"/api/posts", "/api/auth/signup"} & routes
    assert ("/api/admin/access" in routes) == (surface == "admin")
    assert ("/api/advertiser/campaigns" in routes) == (surface == "advertiser")


def test_advertiser_campaigns_require_account_and_only_show_its_rows(
    auth_client, other_client, engine
):
    advertiser_app = service_app("advertiser")
    advertiser_app.dependency_overrides[get_db] = app.dependency_overrides[get_db]

    with TestClient(advertiser_app) as client:
        assert client.get("/api/advertiser/campaigns").status_code == 401
        client.cookies.update(auth_client.cookies)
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
        client.cookies.update(other_client.cookies)
        result = client.get("/api/advertiser/campaigns")
        assert result.status_code == 200
        assert [item["name"] for item in result.json()["items"]] == ["두 번째 캠페인"]
