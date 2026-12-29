"""동시 요청이 스레드와 DB 연결 수를 넘어도 멈추지 않는지 확인한다(#216)."""

import asyncio

import anyio.to_thread
import httpx2
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.pool import QueuePool

from tests.helpers import ONE_DB, signed_up
from tmi_sns.common.ratelimit import limiter
from tmi_sns.core.config import settings
from tmi_sns.db import session as db_session
from tmi_sns.db.base import Base
from tmi_sns.main import app

THREADS, CONNECTIONS, REQUESTS = 4, 2, 20


@pytest.fixture
def small_pool(tmp_path, monkeypatch):
    """운영의 get_db를 그대로 쓰되 연결 2개짜리 풀로 바꾼다."""
    pool = create_engine(
        f"sqlite:///{tmp_path / 'slot.db'}",
        execution_options=ONE_DB,
        poolclass=QueuePool,
        pool_size=CONNECTIONS,
        max_overflow=0,
        pool_timeout=2,
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(pool)
    monkeypatch.setattr(db_session, "engine", pool)
    monkeypatch.setattr(db_session, "slots", asyncio.Semaphore(CONNECTIONS))
    monkeypatch.setattr(settings, "cookie_secure", False)
    limiter.reset()
    yield pool
    limiter.reset()
    pool.dispose()


def login_cookie() -> str:
    with TestClient(app) as api:
        return "; ".join(f"{k}={v}" for k, v in signed_up(api, "tester1").cookies.items())


def burst(cookie: str) -> list[int]:
    async def run() -> list[int]:
        anyio.to_thread.current_default_thread_limiter().total_tokens = THREADS
        transport = httpx2.ASGITransport(app=app)
        async with httpx2.AsyncClient(
            transport=transport, base_url="http://test", headers={"cookie": cookie}, timeout=30
        ) as api:
            # 로그인 확인과 본 처리가 스레드를 따로 얻는 요청이어야 멈춤이 재현된다.
            sent = (api.get("/api/posts", params={"tab": "latest"}) for _ in range(REQUESTS))
            return [response.status_code for response in await asyncio.gather(*sent)]

    return asyncio.run(run())


def test_burst_beyond_threads_and_connections_does_not_stall(small_pool):
    assert burst(login_cookie()) == [200] * REQUESTS
    assert small_pool.pool.checkedout() == 0
    assert db_session.slots._value == CONNECTIONS


def test_waiting_too_long_returns_503(small_pool, monkeypatch):
    cookie = login_cookie()
    monkeypatch.setattr(db_session, "slots", asyncio.Semaphore(0))
    monkeypatch.setattr(db_session, "SLOT_WAIT_SECONDS", 0.05)
    assert burst(cookie) == [503] * REQUESTS
