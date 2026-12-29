"""HAProxy 뒤에서 접속자별로 빈도 제한이 나뉘는지 확인 (#143).

운영에서는 uvicorn이 FORWARDED_ALLOW_IPS에 적힌 프록시의 X-Forwarded-For만 믿고
request.client를 실제 접속자로 바꾼다. 여기서도 같은 uvicorn 설정으로 앱을 감싸 확인한다.
"""

import pytest
from fastapi.testclient import TestClient
from uvicorn import Config

from tmi_sns.main import app

HAPROXY = "192.168.0.201"
ALICE = "203.0.113.10"
BOB = "203.0.113.20"


@pytest.fixture
def via_haproxy(engine, monkeypatch):
    monkeypatch.setenv("FORWARDED_ALLOW_IPS", HAPROXY)
    config = Config(app, log_config=None)
    config.load()
    with TestClient(config.loaded_app, client=(HAPROXY, 50000)) as client:
        yield client


def search(client, forwarded_for):
    headers = [("X-Forwarded-For", value) for value in forwarded_for]
    return client.get("/api/search", params={"q": "a"}, headers=headers).status_code


def login(client, forwarded_for):
    body = {"email": "ghost@example.com", "password": "wrong-pass"}
    headers = {"X-Forwarded-For": forwarded_for}
    return client.post("/api/auth/login", json=body, headers=headers).status_code


def test_anonymous_search_limit_is_per_visitor(via_haproxy):
    assert [search(via_haproxy, [ALICE]) for _ in range(61)] == [200] * 60 + [429]
    assert search(via_haproxy, [BOB]) == 200


def test_login_failure_limit_is_per_visitor(via_haproxy):
    assert [login(via_haproxy, ALICE) for _ in range(6)] == [401] * 5 + [429]
    assert login(via_haproxy, BOB) == 401


def test_forged_forwarded_for_does_not_reset_the_limit(via_haproxy):
    # HAProxy는 접속자가 보낸 X-Forwarded-For 뒤에 실제 주소를 덧붙인다.
    for number in range(60):
        assert search(via_haproxy, [f"198.51.100.{number}", ALICE]) == 200
    assert search(via_haproxy, ["198.51.100.99", ALICE]) == 429
    assert search(via_haproxy, [BOB]) == 200
