"""#144 읽기 전용 대조. 문서와 검색 후보를 각기 다른 페이지로 응답한다."""

import json
from pathlib import Path

import httpx2
import pytest
from sqlalchemy import delete
from sqlalchemy.orm import Session

from tmi_sns.modules.events.models import EventOutbox
from tmi_sns.modules.posts.events import record_post
from tmi_sns.modules.posts.models import Post

ROOT = Path(__file__).resolve().parents[4]
SHARDS = {"total": 1, "successful": 1, "failed": 0}


@pytest.fixture
def job(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "data-pipelines/ingestion/elasticsearch"))
    import compare_posts

    monkeypatch.setattr(compare_posts, "BATCH", 2)
    return compare_posts


@pytest.fixture
def docs(engine):
    rows = []
    with Session(engine) as db:
        for i, status in enumerate(("active", "hidden", "deleted", "ad"), 1):
            post = Post(id=i, author_id=1, title="고양이", content="합성본문", status=status)
            db.add(post)
            if status == "ad":
                continue
            record_post(db, "post.captured", post)
            source = {
                "post_id": i,
                "author_id": 1,
                "status": status,
                "created_at": post.created_at.isoformat(timespec="milliseconds") + "Z",
            }
            if status == "active":
                source.update(title=post.title, content=post.content)
            rows.append({"_id": str(i), "_version": i, "_source": source})
        db.commit()
    return rows


def run(job, engine, docs, broken=None):
    token = "initial"
    closed = False

    def respond(request):
        nonlocal token, closed
        path = request.url.path
        if path == "/tmi-posts-v2/_mapping" and request.method == "GET":
            spec = json.loads((ROOT / "infra/elasticsearch/mappings/posts-v2.json").read_text())
            data = {job.INDEX: spec}
        elif path == "/tmi-posts-v2/_pit" and request.method == "POST":
            data = {"id": token, "_shards": SHARDS}
        elif path == "/_pit" and request.method == "DELETE":
            assert json.loads(request.content) == {"id": token}
            closed = True
            data = {"succeeded": True}
        else:
            assert request.method == "POST" and path == "/_search"
            body = json.loads(request.content)
            assert body["pit"]["id"] == token and body["track_total_hits"]
            token += "x"
            start = body.get("search_after", [0])[0]
            found = docs
            if "query" in body:
                found = docs[:1] if "고양이" in str(body["query"]) else []
            hits = [dict(h, sort=[i], _index=job.INDEX) for i, h in enumerate(found, 1)]
            data = {
                "timed_out": False,
                "pit_id": token,
                "_shards": SHARDS,
                "hits": {
                    "total": {"value": len(found), "relation": "eq"},
                    "hits": hits[start : start + job.BATCH],
                },
            }
            if broken:
                broken(data)
        return httpx2.Response(200, json=data)

    try:
        with (
            httpx2.Client(
                base_url="http://es/tmi-posts-v2/", transport=httpx2.MockTransport(respond)
            ) as es,
            Session(engine) as db,
            job.snapshot(es) as pit,
        ):
            return job.compare(db, es, pit)
    finally:
        assert closed


def test_complete(job, engine, docs):
    report, code = run(job, engine, docs)
    assert code == 0 and report["errors"] == {}
    assert report["es"] == {"active": 1, "hidden": 1, "deleted": 1}
    assert report["db"] == report["es"] | {"ad": 1}
    assert report["queries"][0] == {"db": 1, "es": 1, "difference": 0}
    assert "합성본문" not in str(report)


def test_wrong_source_version_private_text_and_duplicates(job, engine, docs):
    docs[0]["_version"] = 100
    docs[1]["_source"].update(status="active", content="합성본문")
    docs[2] = dict(docs[0], _id="4")
    report, code = run(job, engine, docs)
    assert code == 1
    assert report["errors"] == {
        "missing_deleted": 1,
        "private_text": 2,
        "source": 1,
        "version": 1,
        "invalid_id": 1,
        "extra": 1,
        "duplicate": 1,
    }


def test_missing_version_is_not_inferred_as_one(job, engine, docs):
    with engine.begin() as conn:
        conn.execute(delete(EventOutbox).where(EventOutbox.id == 1))
    report, code = run(job, engine, docs)
    assert code == 2 and report["unknown_versions"] == 1


@pytest.mark.parametrize(
    "broken",
    [
        lambda d: d.update(timed_out=True),
        lambda d: d.update(_shards={**SHARDS, "failed": 1}),
        lambda d: d["hits"]["total"].update(relation="gte"),
        lambda d: d["hits"].update(hits=[]),
        lambda d: d["hits"]["hits"][1].update(sort=[1]),
    ],
)
def test_incomplete_scan_cannot_pass(job, engine, docs, broken):
    with pytest.raises(ValueError):
        run(job, engine, docs, broken)


def test_equal_candidate_counts_can_have_different_ids(job, engine, docs):
    docs[0], docs[1] = docs[1], docs[0]
    report, code = run(job, engine, docs)
    assert code == 1 and report["errors"] == {"query": 1}
    assert report["queries"][0] == {"db": 1, "es": 1, "difference": 2}


def test_empty_comparisons_are_inconclusive(job, engine):
    _, code = run(job, engine, [])
    assert code == 2
