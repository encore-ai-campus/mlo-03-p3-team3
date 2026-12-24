"""공용 테스트 픽스처 (BE-CORE-08).

- engine: 테스트마다 새 SQLite 파일 DB(모든 모듈 테이블 create_all)
- client / new_client(): 앱 TestClient. 회원마다 따로 만들어 쿠키를 나눈다.
- auth_client / other_client: 가입·로그인을 마친 테스트 회원 T1·T2
- check_events: 테스트 중에 생긴 모든 이벤트를 형식 파일과 대조한다(자동)
"""

from collections.abc import Callable, Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.common import event_log
from app.common.ratelimit import limiter
from app.core.config import settings
from app.db.base import Base
from app.db.session import get_db
from app.main import app
from app.modules.events import service as events_service
from app.modules.events.models import EventOutbox
from app.modules.feed.recommend import popular_cache
from tests.contracts import problems
from tests.helpers import signed_up


@pytest.fixture
def engine(monkeypatch, tmp_path_factory) -> Iterator[Engine]:
    # 메모리 DB는 연결 하나를 모든 스레드가 함께 써야 해서, 채팅처럼 요청이 겹치면 Python이 강제
    # 종료되기도 한다. 파일로 두면 운영처럼 요청마다 연결을 따로 쓴다.
    path = tmp_path_factory.mktemp("db") / "test.db"
    test_engine = create_engine(f"sqlite:///{path}", connect_args={"timeout": 30})

    @event.listens_for(test_engine, "connect")
    def fast(connection, _record) -> None:
        connection.execute("PRAGMA journal_mode=WAL")
        connection.execute("PRAGMA synchronous=OFF")

    Base.metadata.create_all(test_engine)

    def get_test_db():
        with Session(test_engine) as session:
            yield session

    monkeypatch.setitem(app.dependency_overrides, get_db, get_test_db)
    # TestClient는 http라서 Secure 쿠키를 보내지 않는다.
    monkeypatch.setattr(settings, "cookie_secure", False)
    limiter.reset()
    popular_cache.clear()
    try:
        yield test_engine
    finally:
        limiter.reset()
        test_engine.dispose()


@pytest.fixture(autouse=True)
def check_events(request, monkeypatch) -> Iterator[None]:
    """서버가 남긴 이벤트가 contracts/events와 다르거나 형식 파일이 없으면 그 테스트를 실패시킨다.

    요청을 처리하는 중에 멈추지 않도록 모아 두었다가 끝날 때 알린다.
    """
    if request.node.get_closest_marker("any_event"):
        yield
        return
    wrong: list[str] = []

    def written(_mapper, _connection, row: EventOutbox) -> None:
        message = {
            "event_id": row.event_id,
            "event_seq": row.id,
            "event_type": row.event_type,
            "schema_version": row.schema_version,
            "occurred_at": row.occurred_at.isoformat(timespec="milliseconds") + "Z",
            "aggregate_type": row.aggregate_type,
            "aggregate_id": row.aggregate_id,
            "payload": row.payload,
        }
        wrong.extend(problems(message))

    publish = event_log.publish

    def published(message: dict, key: int | None = None) -> bool:
        wrong.extend(problems(message))
        return publish(message, key)

    event.listen(EventOutbox, "after_insert", written)
    monkeypatch.setattr(event_log, "publish", published)
    monkeypatch.setattr(events_service, "publish", published)
    try:
        yield
    finally:
        event.remove(EventOutbox, "after_insert", written)
    assert not wrong, "\n".join(sorted(set(wrong)))


@pytest.fixture
def new_client(engine) -> Iterator[Callable[[], TestClient]]:
    clients: list[TestClient] = []

    def make() -> TestClient:
        client = TestClient(app)
        clients.append(client)
        return client

    try:
        yield make
    finally:
        for client in clients:
            client.close()


@pytest.fixture
def client(new_client) -> TestClient:
    return new_client()


@pytest.fixture
def auth_client(new_client) -> TestClient:
    """테스트 회원 T1(handle tester1)."""
    return signed_up(new_client(), "tester1")


@pytest.fixture
def other_client(new_client) -> TestClient:
    """테스트 회원 T2(handle tester2)."""
    return signed_up(new_client(), "tester2")
