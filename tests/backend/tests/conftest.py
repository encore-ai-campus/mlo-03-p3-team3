"""공용 테스트 픽스처 (BE-CORE-08).

- engine: 테스트마다 새 SQLite 파일 DB(모든 모듈 테이블 create_all)
- client / new_client(): 앱 TestClient. 회원마다 따로 만들어 쿠키를 나눈다.
- auth_client / other_client: 가입·로그인을 마친 테스트 회원 T1·T2
- split_db: tmi, tmi_admin처럼 나눠 둔 DB. 배치 시험이 쓴다
- spark / store: 배치 시험의 Spark와 데이터 레이크. pyspark가 없으면 건너뛴다
- --spark-part: Spark 시험을 나눠 돌리고, 건너뛴 시험이 있으면 실패시킨다(CI)
- check_events: 테스트 중에 생긴 모든 이벤트를 형식 파일과 대조한다(자동)
"""

from collections.abc import Callable, Iterator
from datetime import datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from tests.contracts import problems
from tests.helpers import ONE_DB, PASSWORD, signed_up
from tmi_admin.common.ratelimit import limiter as admin_limiter
from tmi_admin.core.config import settings as admin_settings
from tmi_admin.db.base import Base as AdminBase
from tmi_admin.db.session import get_db as get_admin_db
from tmi_admin.main import app as admin_app
from tmi_admin.modules.events.models import EventOutbox as AdminOutbox
from tmi_advertiser.common.ratelimit import limiter as advertiser_limiter
from tmi_advertiser.core.config import settings as advertiser_settings
from tmi_advertiser.db.session import get_db as get_advertiser_db
from tmi_advertiser.main import app as advertiser_app
from tmi_sns.common import event_log
from tmi_sns.common.outbox import ACTIVITY_ENVELOPE
from tmi_sns.common.ratelimit import limiter
from tmi_sns.core.config import settings
from tmi_sns.db.base import Base
from tmi_sns.db.session import get_db
from tmi_sns.main import app
from tmi_sns.modules.ads.models import AdPolicy
from tmi_sns.modules.events import service as events_service
from tmi_sns.modules.events.models import EventOutbox
from tmi_sns.modules.feed.recommend import popular_cache
from tmi_sns.modules.feed.related import related_tags


def pytest_addoption(parser) -> None:
    parser.addoption("--spark-part", default="", help="나눈 것 중 몇째인지. 예: 1/4")


def pytest_collection_modifyitems(config, items) -> None:
    if part := config.getoption("spark_part"):
        turn, parts = map(int, part.split("/"))
        # 오래 걸리는 시험(slow)이 한 묶음에 몰리거나 마지막에 혼자 남지 않게 앞에 둔다.
        items.sort(key=lambda item: item.get_closest_marker("slow") is None)
        items[:] = items[turn - 1 :: parts]


@pytest.hookimpl(wrapper=True)
def pytest_runtest_makereport(item):
    report = yield
    if report.skipped and item.config.getoption("spark_part"):
        report.outcome = "failed"
    return report


@pytest.fixture
def engine(monkeypatch, tmp_path_factory) -> Iterator[Engine]:
    # 메모리 DB는 연결 하나를 모든 스레드가 함께 써야 해서, 채팅처럼 요청이 겹치면 Python이 강제
    # 종료되기도 한다. 파일로 두면 운영처럼 요청마다 연결을 따로 쓴다.
    path = tmp_path_factory.mktemp("db") / "test.db"
    test_engine = create_engine(
        f"sqlite:///{path}", connect_args={"timeout": 30}, execution_options=ONE_DB
    )

    @event.listens_for(test_engine, "connect")
    def fast(connection, _record) -> None:
        connection.execute("PRAGMA journal_mode=WAL")
        connection.execute("PRAGMA synchronous=OFF")

    Base.metadata.create_all(test_engine)
    AdminBase.metadata.create_all(test_engine)
    # 스키마 SQL이 처음 넣는 클릭 단가
    with Session(test_engine) as session:
        session.add(
            AdPolicy(cpc_amount=100, review_guide="심사 기준", effective_from=datetime(2026, 1, 1))
        )
        session.commit()

    def get_test_db():
        with Session(test_engine) as session:
            yield session

    for surface, dependency, config, cookie in (
        (app, get_db, settings, "tmi_session"),
        (admin_app, get_admin_db, admin_settings, "tmi_admin_session"),
        (advertiser_app, get_advertiser_db, advertiser_settings, "tmi_advertiser_session"),
    ):
        monkeypatch.setitem(surface.dependency_overrides, dependency, get_test_db)
        monkeypatch.setattr(config, "cookie_secure", False)
        monkeypatch.setattr(config, "session_cookie_name", cookie)
    limiters = (limiter, admin_limiter, advertiser_limiter)
    for rate_limiter in limiters:
        rate_limiter.reset()
    popular_cache.clear()
    related_tags.clear()
    try:
        yield test_engine
    finally:
        for rate_limiter in limiters:
            rate_limiter.reset()
        test_engine.dispose()


@pytest.fixture
def split_db(tmp_path):
    """이름마다 파일이 따로인 SQLite. 예: split_db("tmi", "tmi_admin", CHAR_LENGTH=len)"""
    made = []

    def connect(*names: str, **functions) -> Engine:
        engine = create_engine("sqlite://")

        @event.listens_for(engine, "connect")
        def attach(connection, _record) -> None:
            for name, function in functions.items():
                connection.create_function(name, 1, function)
            for name in names:
                connection.execute(f"ATTACH DATABASE '{(tmp_path / name).as_posix()}.db' AS {name}")

        made.append(engine)
        return engine

    yield connect
    for engine in made:
        engine.dispose()


@pytest.fixture(scope="module")
def spark(request):
    pytest.importorskip("pyspark")
    from ad_mart import session

    made = session(request.module.__name__)
    made.sparkContext.setLogLevel("ERROR")
    yield made
    made.stop()


@pytest.fixture
def store(spark, tmp_path):
    from lake import Lake

    return Lake(spark, (tmp_path / "lake").as_uri())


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
        if ACTIVITY_ENVELOPE in row.payload:
            wrong.extend(problems(row.payload[ACTIVITY_ENVELOPE]))
            return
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

    for outbox in (EventOutbox, AdminOutbox):
        event.listen(outbox, "after_insert", written)
    monkeypatch.setattr(event_log, "publish", published)
    monkeypatch.setattr(events_service, "publish", published)
    try:
        yield
    finally:
        for outbox in (EventOutbox, AdminOutbox):
            event.remove(outbox, "after_insert", written)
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


@pytest.fixture
def admin_client(engine) -> Iterator[TestClient]:
    with TestClient(admin_app) as client:
        yield client


@pytest.fixture
def advertiser_client(engine) -> Iterator[TestClient]:
    with TestClient(advertiser_app) as client:
        yield client


@pytest.fixture
def staff_login(engine) -> Iterator[Callable[[str], TestClient]]:
    clients: list[TestClient] = []

    def login(handle: str) -> TestClient:
        client = TestClient(admin_app)
        clients.append(client)
        response = client.post(
            "/api/auth/login", json={"email": f"{handle}@example.com", "password": PASSWORD}
        )
        assert response.status_code == 200, response.text
        return client

    try:
        yield login
    finally:
        for client in clients:
            client.close()


@pytest.fixture
def staff_client(auth_client, staff_login) -> TestClient:
    return staff_login("tester1")


@pytest.fixture
def staff_other(other_client, staff_login) -> TestClient:
    return staff_login("tester2")
