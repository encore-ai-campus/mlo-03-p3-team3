"""#412 회원·태그 검색. 실제 DB와 API를 쓰고 ES 응답과 Kafka 전달 순서만 제어한다."""

import importlib.util
import json
from pathlib import Path
from unittest.mock import Mock

import httpx2
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from tests.events.test_publisher import publisher
from tests.search.test_search import create
from tmi_sns.modules.events.models import EventOutbox

ROOT = Path(__file__).resolve().parents[4]
spec = importlib.util.spec_from_file_location(
    "directory_index", ROOT / "data-pipelines/ingestion/elasticsearch/directory_index.py"
)
index = importlib.util.module_from_spec(spec)
spec.loader.exec_module(index)


def message(engine, name):
    with Session(engine) as db:
        row = db.scalar(select(EventOutbox).where(EventOutbox.event_type == name))
        return publisher.message(row)


def test_backfill_live_change_and_old_events_cannot_overwrite(engine, auth_client):
    stored = {}

    def respond(request):
        if request.url.path == "/_refresh":
            return httpx2.Response(200, json={"_shards": {"failed": 0}})
        assert request.url.path == "/_bulk"
        lines = iter(map(json.loads, request.content.splitlines()))
        items = []
        for action in lines:
            ((op, attrs),) = action.items()
            key, source = attrs["_id"], next(lines)
            previous = stored.get(key, (0, {}))[0]
            version = 1 if op == "create" else attrs["version"]
            if op == "index":
                assert attrs["version_type"] == "external"
            status = {"_id": key, "status": 201}
            if version <= previous:
                status.update(status=409, error={"type": "version_conflict_engine_exception"})
            else:
                stored[key] = (version, source)
            items.append({op: status})
        return httpx2.Response(200, json={"items": items})

    with httpx2.Client(base_url="http://es/", transport=httpx2.MockTransport(respond)) as es:
        with Session(engine) as db:
            snapshot = index.documents(db, "user")
        registration = json.loads(message(engine, "account.created")["value"])
        assert auth_client.patch("/api/me/profile", json={"nickname": "새이름"}).is_success
        # #413에서 보내는 회원 번호와 변경 순번만 사용한다.
        changed = dict(registration, event_type="account.nickname_changed", event_seq=2)
        index.apply_event(es, engine, index.OPS, changed)
        index.store(es, "user", snapshot)
        index.backfill(es, engine)
        for body in (changed, registration):
            index.apply_event(es, engine, index.OPS, body)
        assert stored["user:1"] == (
            3,
            {"kind": "user", "handle": "tester1", "nickname": "새이름", "check_collation": False},
        )
        create(auth_client, tags=["커피"])
        post = message(engine, "post.created")
        index.apply_event(es, engine, post["topic"], json.loads(post["value"]))
        assert stored["tag:1"][1] == {"kind": "tag", "tag": "커피"}
        assert auth_client.delete("/api/me").is_success
        end = json.loads(message(engine, "account.withdrawn")["value"])
        for body in (end, changed, registration):
            index.apply_event(es, engine, index.OPS, body)
        assert stored["user:1"] == (end["event_seq"] + 1, {"kind": "withdrawn"})


def test_failed_bulk_is_replayed_before_committing_offset(engine, auth_client):
    msg = message(engine, "account.created")
    record = Mock()
    record.error.return_value = None
    record.topic.return_value = msg["topic"]
    record.value.return_value = msg["value"]
    consumer = Mock()
    consumer.poll.side_effect = [record, record, KeyboardInterrupt]
    consumer.commit.return_value = [Mock(error=None)]
    replies = iter([503, 201])

    def respond(request):
        action, source = map(json.loads, request.content.splitlines())
        assert source["nickname"] == "닉네임 tester1"
        assert action["index"]["version"] == json.loads(msg["value"])["event_seq"] + 1
        return httpx2.Response(
            200, json={"items": [{"index": {"_id": "user:1", "status": next(replies)}}]}
        )

    with httpx2.Client(base_url="http://es/", transport=httpx2.MockTransport(respond)) as es:
        with pytest.raises(RuntimeError, match="색인 실패"):
            index.consume(es, engine, consumer)
        consumer.commit.assert_not_called()
        consumer.close.assert_called_once()
        with pytest.raises(KeyboardInterrupt):
            index.consume(es, engine, consumer)
        consumer.commit.assert_called_once_with(message=record, asynchronous=False)
