"""ES 장애 시 미완성 결과를 0건으로 표시하거나 DB에 무제한 전가하지 않는다."""

import json
from concurrent.futures import ThreadPoolExecutor
from threading import Event

import httpx2
import pytest
from sqlalchemy.orm import Session

from tests.search.test_elasticsearch import hits, post
from tmi_sns.core.config import settings
from tmi_sns.core.errors import AppError
from tmi_sns.modules.search import es_repository as es
from tmi_sns.modules.search import failover

PARAMS = {"q": "고양이", "scope": "posts"}


def test_auth_error_does_not_trigger_db_search(es_api, monkeypatch):
    api, _, replies = es_api
    monkeypatch.setattr(failover, "fallback", lambda *args: pytest.fail("권한 오류 우회"))
    for status in (401, 403, 404):
        replies.append(httpx2.Response(status))
        assert api.get("/api/search", params=PARAMS).status_code == 503


def test_cursor_and_unsupported_dialect_are_rejected(es_api, engine, monkeypatch):
    monkeypatch.setattr(settings, "search_db_fallback_enabled", True)
    monkeypatch.setattr(failover, "budget", failover.Budget())
    with Session(engine) as db:
        for cursor in ("next", None):
            with pytest.raises(AppError) as err:
                failover.fallback(db, None, 101, cursor)
            assert err.value.status_code == 503
            if cursor:
                assert failover.budget.next_at == 0


def test_repeated_partial_errors_open_then_recover(es_api, monkeypatch, caplog):
    api, requests, replies = es_api
    monkeypatch.setattr(failover, "_counts", failover.Counter())
    clock = [10]
    monkeypatch.setattr(failover, "monotonic", lambda: clock[0])
    for _ in range(3):
        data = hits().json()
        data["_shards"]["failed"] = 1
        replies.append(httpx2.Response(200, json=data))
    replies.append(hits())
    for _ in range(4):
        assert api.get("/api/search", params=PARAMS).status_code == 503
    assert len(requests) == 3
    assert "search.completed" not in caplog.text and "partial" in caplog.text
    clock[0] += failover.PAUSE
    assert api.get("/api/search", params=PARAMS).status_code == 200
    assert len(requests) == 4 and "recovered" in caplog.text


def test_only_one_probe_and_old_success_does_not_close_new_outage(monkeypatch):
    clock = [0]
    monkeypatch.setattr(failover, "monotonic", lambda: clock[0])
    gate = failover.Circuit()
    old = gate.enter()
    for _ in range(3):
        gate.finish(gate.enter(), "timeout")
    gate.finish(old, None)
    assert gate.enter() is None
    clock[0] += failover.PAUSE
    with ThreadPoolExecutor(max_workers=4) as pool:
        tokens = list(pool.map(lambda _: gate.enter(), range(5)))
    assert tokens.count(None) == 4
    gate.finish(next(t for t in tokens if t is not None), "connection")
    assert gate.enter() is None
    clock[0] += failover.PAUSE
    gate.finish(gate.enter(), None)
    assert gate.enter() is not None


@pytest.mark.parametrize(
    "error,reason", [(httpx2.ReadTimeout, "timeout"), (httpx2.ConnectError, "connection")]
)
def test_transport_errors_hide_original_message(error, reason, caplog):
    def broken(_):
        raise error("private")

    with httpx2.Client(base_url="http://es/", transport=httpx2.MockTransport(broken)) as client:
        with pytest.raises(failover.Unavailable) as exc:
            es._fetch(client, {"size": 1})
        assert str(exc.value) == reason
        assert "private" not in caplog.text


def test_fallback_rechecks_visibility_and_escapes_sql_pattern(
    es_api, auth_client, other_client, engine, monkeypatch, caplog
):
    api, _, replies = es_api
    monkeypatch.setattr(failover, "_counts", failover.Counter())
    assert auth_client.put("/api/users/tester2/block").is_success
    api.cookies.update(auth_client.cookies)
    monkeypatch.setattr(settings, "search_db_fallback_enabled", True)
    monkeypatch.setattr(failover, "_limited", lambda db, stmt: db.execute(stmt).all())
    monkeypatch.setattr(failover, "budget", failover.Budget())
    with Session(engine) as db:
        db.add_all(
            [
                post(1, title="고양이%"),
                post(2, title="고양이%"),
                post(3, title="고양이%", status="hidden"),
                post(4, title="고양이%", status="deleted"),
                post(5, title="고양이%", author_id=2),
                post(6, title="고양이들"),
            ]
        )
        db.commit()
    replies.append(httpx2.Response(503))
    res = api.get("/api/search", params=PARAMS | {"q": "고양이%"})
    assert res.status_code == 200
    assert [p["id"] for p in res.json()["items"]] == [2, 1]
    assert res.json()["counts"]["posts"] == 2
    assert "fallback_success" in caplog.text
    assert not any(
        "고양이" in r.getMessage() for r in caplog.records if r.name == failover.__name__
    )


def test_incomplete_fallback_does_not_emit_empty_search(
    es_api, auth_client, engine, monkeypatch, caplog
):
    api, _, replies = es_api
    monkeypatch.setattr(settings, "search_db_fallback_enabled", True)
    monkeypatch.setattr(failover, "budget", failover.Budget())
    monkeypatch.setattr(failover, "MAX_ROWS", 2)
    monkeypatch.setattr(failover, "_limited", lambda db, stmt: db.execute(stmt).all())
    with Session(engine) as db:
        db.add_all([post(i, title="수정됨") for i in range(1, 4)])
        db.commit()
    replies.append(httpx2.Response(503))
    assert api.get("/api/search", params=PARAMS).status_code == 503
    assert not [
        r
        for r in caplog.records
        if r.name == "app.events"
        and json.loads(r.getMessage()).get("event_type") == "search.completed"
    ]


def test_fallback_never_queues_and_has_a_rate_limit(monkeypatch):
    clock = [0]
    monkeypatch.setattr(failover, "monotonic", lambda: clock[0])
    budget = failover.Budget()
    entered, release = Event(), Event()

    def held():
        with budget:
            entered.set()
            release.wait(5)

    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(held)
        assert entered.wait(2)
        try:
            clock[0] = 5
            with pytest.raises(AppError):
                with budget:
                    pytest.fail("동시 실행")
        finally:
            release.set()
        future.result()
    with budget:
        pass
    with pytest.raises(AppError):
        with budget:
            pytest.fail("초당 제한 위반")
