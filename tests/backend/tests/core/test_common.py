from datetime import datetime

import pytest

from tmi_sns.core.errors import AppError
from tmi_sns.core.pagination import decode_cursor, encode_cursor
from tmi_sns.db.session import get_db
from tmi_sns.main import app


def test_cursor_round_trip():
    created_at = datetime(2026, 12, 18, 5, 0, 0, 123000)
    assert decode_cursor(encode_cursor(created_at, 42)) == (created_at, 42)


@pytest.mark.parametrize("cursor", ["!!!", "e30", "eyJjIjoxLCJpIjoiYSJ9"])
def test_bad_cursor_is_rejected(cursor):
    with pytest.raises(AppError) as error:
        decode_cursor(cursor)
    assert error.value.code == "INVALID_CURSOR"


def test_bad_cursor_returns_422_code(client):
    response = client.get("/api/posts", params={"cursor": "broken"})
    assert response.status_code == 422
    assert response.json()["code"] == "INVALID_CURSOR"


def test_request_id_is_echoed_or_generated(client):
    echoed = client.get("/api/health", headers={"X-Request-ID": "req-123"})
    assert echoed.headers["x-request-id"] == "req-123"

    generated = client.get("/api/health", headers={"X-Request-ID": "bad id\n"})
    assert generated.headers["x-request-id"] not in {"", "bad id\n"}


def test_request_id_fits_audit_log(client):
    for size in (36, 37):
        value = "a" * size
        stored = client.get("/api/health", headers={"X-Request-ID": value}).headers["x-request-id"]
        assert 0 < len(stored) <= 36
        assert (stored == value) == (size == 36)


def test_foreign_origin_cannot_change_state(client):
    response = client.post(
        "/api/auth/logout", headers={"Origin": "https://evil.example", "X-Request-ID": "r1"}
    )
    assert response.status_code == 403
    assert response.json()["code"] == "FORBIDDEN"
    assert response.headers["x-request-id"] == "r1"


def test_same_origin_and_allowed_origin_pass(client, monkeypatch):
    from tmi_sns.core.config import settings

    same = client.post("/api/auth/logout", headers={"Origin": "http://testserver"})
    assert same.status_code == 204

    monkeypatch.setattr(settings, "allowed_origins", ["http://localhost:5173"])
    allowed = client.post("/api/auth/logout", headers={"Origin": "http://localhost:5173"})
    assert allowed.status_code == 204


def test_missing_database_returns_503(client, monkeypatch):
    def no_db():
        from tmi_sns.core.errors import service_unavailable

        raise service_unavailable()

    monkeypatch.setitem(app.dependency_overrides, get_db, no_db)
    response = client.get("/api/posts")
    assert response.status_code == 503
    assert response.json()["code"] == "SERVICE_UNAVAILABLE"


def test_database_error_returns_503_without_details(auth_client, engine):
    with engine.connect() as connection:
        connection.exec_driver_sql("PRAGMA query_only = ON")

    response = auth_client.post("/api/posts", json={"title": "제목", "content": "본문"})

    assert response.status_code == 503
    assert response.json() == {
        "detail": "잠시 후 다시 시도해 주세요.",
        "code": "SERVICE_UNAVAILABLE",
    }
