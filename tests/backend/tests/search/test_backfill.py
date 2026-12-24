import json
from pathlib import Path

import httpx2
import pytest
from sqlalchemy.orm import Session

from tmi_sns.modules.posts.models import Post


@pytest.fixture
def job(monkeypatch):
    path = Path(__file__).resolve().parents[4] / "data-pipelines/ingestion/elasticsearch"
    monkeypatch.syspath_prepend(str(path))
    import backfill

    monkeypatch.setattr(backfill.time, "sleep", lambda _: None)
    return backfill


def test_backfill_resume_and_retry_failed_items_only(job, engine, auth_client):
    with Session(engine) as db:
        for i, status in enumerate(
            ["active", "hidden", "active", "deleted", "active", "active"], 1
        ):
            db.add(Post(id=i, author_id=1, title="고양이", content="한\n줄", status=status))
        db.commit()

    batches = []

    def reply(request):
        if request.url.path == "/posts/_refresh":
            assert batches == [[3, 5], [5], [6]]
            return httpx2.Response(200, json={"_shards": {"failed": 0}})
        assert request.url.path == "/posts/_bulk"
        assert request.headers["content-type"] == "application/x-ndjson"
        assert request.content.endswith(b"\n")
        lines = [json.loads(line) for line in request.content.splitlines()]
        actions, docs = lines[::2], lines[1::2]
        batches.append([d["post_id"] for d in docs])
        items = []
        for action, doc in zip(actions, docs, strict=True):
            key = str(doc["post_id"])
            assert action == {"index": {"_id": key}}
            assert set(doc) == {"post_id", "author_id", "status", "title", "content", "created_at"}
            assert doc["created_at"].endswith("Z")
            assert doc["content"] == "한\n줄" and doc["status"] == "active"
            status = 429 if key == "5" and len(batches) == 1 else 201
            items.append({"index": {"_id": key, "status": status}})
        return httpx2.Response(200, json={"items": items})

    with httpx2.Client(base_url="http://es/posts/", transport=httpx2.MockTransport(reply)) as es:
        assert job.backfill(es, engine, batch_size=2, after_id=1) == 3


@pytest.mark.parametrize(("status", "attempts"), [(400, 1), (503, 3)])
def test_bulk_stops_on_permanent_or_repeated_error(job, status, attempts):
    calls = []

    def reply(request):
        calls.append(request)
        return httpx2.Response(200, json={"items": [{"index": {"_id": "7", "status": status}}]})

    with httpx2.Client(base_url="http://es/posts/", transport=httpx2.MockTransport(reply)) as es:
        with pytest.raises(RuntimeError, match="게시물 7"):
            job.bulk(es, [{"post_id": 7}])
    assert len(calls) == attempts


def test_prepare_checks_mapping_and_rejects_alias(job):
    spec = json.loads(job.MAPPING.read_text(encoding="utf-8"))

    def reply(request):
        if request.method == "PUT":
            assert json.loads(request.content) == spec
            return httpx2.Response(200, json={"acknowledged": True})
        assert request.url.path.endswith("/_mapping")
        return httpx2.Response(200, json={"posts-v1": spec})

    with httpx2.Client(base_url="http://es/posts-v1/", transport=httpx2.MockTransport(reply)) as es:
        job.prepare(es, "posts-v1", create=True)
        with pytest.raises(RuntimeError, match="매핑"):
            job.prepare(es, "posts", create=False)
        spec["mappings"]["properties"]["title"]["analyzer"] = "standard"
        with pytest.raises(RuntimeError, match="title"):
            job.prepare(es, "posts-v1", create=False)
