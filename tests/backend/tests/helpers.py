"""테스트 도우미. 픽스처는 conftest.py에 있다."""

from fastapi.testclient import TestClient
from sqlalchemy import update
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from tmi_sns.modules.accounts.models import User

PASSWORD = "test-password-1"


def signup_payload(name: str, **overrides) -> dict:
    payload = {
        "email": f"{name}@example.com",
        "password": PASSWORD,
        "handle": name,
        "nickname": f"닉네임 {name}",
        "agreements": [
            {"type": "terms", "version": "2026-12"},
            {"type": "privacy", "version": "2026-12"},
        ],
    }
    payload.update(overrides)
    return payload


def signed_up(client: TestClient, handle: str) -> TestClient:
    response = client.post("/api/auth/signup", json=signup_payload(handle))
    assert response.status_code == 201, response.text
    return client


def set_user(engine: Engine, handle: str, **values) -> None:
    """관리자 API 전까지 운영 상태(정지·역할)를 테스트에서 직접 바꾼다(BE-SAFE-05)."""
    with Session(engine) as session:
        session.execute(update(User).where(User.handle == handle).values(**values))
        session.commit()


# SQLite에는 데이터베이스 구분이 없어 tmi_ads, tmi_admin의 표도 한 파일에 만든다.
ONE_DB = {"schema_translate_map": {"tmi_ads": None, "tmi_admin": None}}
