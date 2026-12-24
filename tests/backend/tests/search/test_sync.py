"""변경분 동기화(data-pipelines/ingestion/elasticsearch/sync.py). ES는 메모리로 흉내 낸다."""

import json
from datetime import timedelta
from pathlib import Path

import httpx2
import pytest
from sqlalchemy import update
from sqlalchemy.orm import Session

from tests.posts.test_reactions import create
from tmi_sns.common.outbox import write_event
from tmi_sns.db.base import utcnow
from tmi_sns.modules.events.models import EventOutbox
from tmi_sns.modules.moderation.models import Action
from tmi_sns.modules.posts.models import Post

DAY = 86400


class FakeEs:
    """_bulk와 전체 조회만 아는 가짜 ES. fail에 넣은 상태 코드를 먼저 돌려준다."""

    def __init__(self):
        self.docs: dict[int, dict] = {}
        self.fail: list[int] = []
        self.reject: set[int] = set()
        self.bulks = 0

    def __call__(self, request):
        if request.url.path.endswith("/_search"):
            body = json.loads(request.content)
            after = body.get("search_after", [0])[0]
            ids = sorted(i for i in self.docs if i > after)[: body["size"]]
            hits = [{"_id": str(i), "sort": [i]} for i in ids]
            data = {"timed_out": False, "_shards": {"failed": 0}, "hits": {"hits": hits}}
            return httpx2.Response(200, json=data)
        self.bulks += 1
        if self.fail:
            return httpx2.Response(self.fail.pop(0))
        lines, items = [json.loads(line) for line in request.content.splitlines()], []
        while lines:
            action, target = next(iter(lines.pop(0).items()))
            key = int(target["_id"])
            if action == "index":
                doc = lines.pop(0)
                status = 400 if key in self.reject else 201
                if status == 201:
                    self.docs[key] = doc
            else:
                status = 200 if self.docs.pop(key, None) else 404
            items.append({action: {"_id": str(key), "status": status}})
        return httpx2.Response(200, json={"items": items})


@pytest.fixture
def sync(monkeypatch):
    path = Path(__file__).resolve().parents[4] / "data-pipelines/ingestion/elasticsearch"
    monkeypatch.syspath_prepend(str(path))
    import sync

    monkeypatch.setattr(sync.time, "sleep", lambda _: None)
    return sync


@pytest.fixture
def es():
    return FakeEs()


@pytest.fixture
def syncer(sync, es, engine, tmp_path):
    with httpx2.Client(base_url="http://es/posts/", transport=httpx2.MockTransport(es)) as client:
        yield sync.Syncer(client, engine, tmp_path / "state.json", DAY)


def age_events(engine, minutes: int) -> None:
    with Session(engine) as db:
        db.execute(update(EventOutbox).values(occurred_at=utcnow() - timedelta(minutes=minutes)))
        db.commit()


def test_api_changes_reach_index(syncer, es, auth_client):
    syncer.step()
    post_id = create(auth_client, content="처음 내용")["id"]
    syncer.step()
    assert es.docs[post_id]["content"] == "처음 내용"

    assert auth_client.patch(f"/api/posts/{post_id}", json={"content": "바뀐 내용"}).is_success
    syncer.step()
    assert es.docs[post_id]["content"] == "바뀐 내용"

    assert auth_client.delete(f"/api/posts/{post_id}").is_success
    syncer.step()
    assert post_id not in es.docs


@pytest.mark.any_event
def test_hide_and_restore_by_moderation(syncer, es, engine, auth_client):
    post_id = create(auth_client)["id"]
    syncer.step()

    def moderate(action_id: int, target_type: str, status: str) -> None:
        with Session(engine) as db:
            db.execute(update(Post).where(Post.id == post_id).values(status=status))
            db.add(
                Action(
                    id=action_id,
                    operator_id=1,
                    action_type="hide",
                    target_type=target_type,
                    target_id=post_id,
                    reason="시험",
                    idempotency_key=str(action_id),
                )
            )
            write_event(db, "moderation.action_applied", "moderation_action", action_id, {})
            db.commit()
        syncer.step()

    moderate(901, "post", "hidden")
    assert post_id not in es.docs
    moderate(902, "post", "active")
    assert post_id in es.docs
    # 회원·댓글 조치의 번호를 글 번호로 읽지 않는다.
    before = es.bulks
    moderate(903, "comment", "active")
    assert es.bulks == before


def test_failure_keeps_position_and_retries(sync, syncer, es, auth_client):
    syncer.step()
    post_id = create(auth_client)["id"]
    es.fail = [503, 503, 503]
    with pytest.raises(httpx2.HTTPStatusError):
        syncer.step()
    assert post_id not in es.docs
    syncer.step()
    assert post_id in es.docs


@pytest.mark.any_event
def test_late_commit_is_not_skipped(syncer, es, engine, auth_client):
    """번호가 앞선 이벤트가 나중에 커밋돼도 반영한다."""
    first, second = create(auth_client)["id"], create(auth_client)["id"]
    syncer.step()
    es.docs.clear()
    with Session(engine) as db:
        last = write_event(db, "post.updated", "post", second, {})
        db.flush()
        last.id += 5
        db.commit()
        late_id = last.id - 3
    syncer.step()
    assert set(es.docs) == {second}
    with Session(engine) as db:
        write_event(db, "post.updated", "post", first, {}).id = late_id
        db.commit()
    syncer.step()
    assert set(es.docs) == {first, second}


def test_events_are_applied_once_and_position_moves_after_settle(syncer, es, engine, auth_client):
    create(auth_client)
    syncer.step()
    done, position = es.bulks, syncer.state.last_event_id
    syncer.step()
    assert es.bulks == done and syncer.state.last_event_id == position == 0
    age_events(engine, 10)
    syncer.step()
    assert es.bulks == done and syncer.state.last_event_id > 0 and not syncer.seen


def test_restart_continues_without_full_reconcile(sync, syncer, es, engine, auth_client):
    create(auth_client)
    syncer.step()
    es.docs.clear()
    age_events(engine, 10)
    post_id = create(auth_client)["id"]
    again = sync.Syncer(syncer.client, engine, syncer.path, DAY)
    again.step()
    assert post_id in es.docs and again.state.reconciled_at == syncer.state.reconciled_at


def test_reconcile_fixes_missing_and_leftover(sync, syncer, es, engine, auth_client, monkeypatch):
    monkeypatch.setattr(sync, "BATCH", 2)
    kept = [create(auth_client)["id"] for _ in range(3)]
    with Session(engine) as db:
        db.add(Post(id=500, author_id=1, title="숨김", content="글", status="hidden"))
        db.commit()
    es.docs = {500: {}, 999: {}}
    assert sync.reconcile(syncer.client, engine) == (3, 2)
    assert sorted(es.docs) == kept


def test_rejected_document_does_not_block_others(syncer, es, auth_client, caplog):
    syncer.step()
    bad, good = create(auth_client, content="비밀 본문")["id"], create(auth_client)["id"]
    es.reject = {bad}
    syncer.step()
    assert good in es.docs and bad not in es.docs
    assert f"게시물 {bad} 반영 거부" in caplog.text and "비밀 본문" not in caplog.text


def test_many_events_are_read_in_pages(sync, engine, auth_client, monkeypatch):
    monkeypatch.setattr(sync, "BATCH", 2)
    ids = [create(auth_client)["id"] for _ in range(5)]
    with Session(engine) as db:
        changes, settled = sync.read_changes(db, 0, set())
    assert list(changes.values()) == ids and settled == 0
    age_events(engine, 10)
    with Session(engine) as db:
        changes, settled = sync.read_changes(db, 0, set())
    assert settled == max(changes)
