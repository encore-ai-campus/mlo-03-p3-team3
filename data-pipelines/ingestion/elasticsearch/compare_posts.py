"""#144 MariaDB와 게시물 v2를 한 번 대조한다. 원문과 식별자는 출력하지 않는다."""

import argparse
import json
import sys
from collections import Counter
from contextlib import contextmanager

import backfill
import httpx2
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session
from tmi_sns.db import elasticsearch
from tmi_sns.modules.events.models import EventOutbox
from tmi_sns.modules.posts.models import Post
from tmi_sns.modules.search.es_repository import _query
from tmi_sns.modules.search.service import _posts_stmt

INDEX = "tmi-posts-v2"
BATCH = 500
STATES = ("active", "hidden", "deleted")
EVENTS = ("created", "updated", "hidden", "restored", "deleted", "captured")
TERMS = ("고양이", "커피", "서울", "테스트")


def require(condition):
    if not condition:
        raise ValueError("대조 근거 부족")


def complete_shards(data):
    shards = data["_shards"]
    require(shards["total"] == shards["successful"] > 0 and shards["failed"] == 0)


@contextmanager
def snapshot(es):
    # 생성·새로 고침 없이 물리 인덱스만 읽고, 마지막으로 받은 검색 컨텍스트를 닫는다.
    mapping = backfill.MAPPING.with_name("posts-v2.json")
    expected = json.loads(mapping.read_text(encoding="utf-8"))["mappings"]["properties"]
    result = es.get("_mapping").raise_for_status().json()
    require(set(result) == {INDEX})
    actual = result[INDEX]["mappings"]
    require(actual.get("dynamic") is False or actual.get("dynamic") == "false")
    require(actual["properties"].keys() == expected.keys())
    for field, spec in expected.items():
        for key in ("type", "analyzer"):
            require(actual["properties"][field].get(key) == spec.get(key))
    params = {"keep_alive": "2m", "allow_partial_search_results": "false"}
    opened = es.post("_pit", params=params).raise_for_status().json()
    pit = {"id": opened["id"], "keep_alive": "2m"}
    require(isinstance(pit["id"], str) and pit["id"])
    try:
        complete_shards(opened)
        yield pit
    finally:
        closed = es.request(
            "DELETE", es.base_url.join("../_pit"), json={"id": pit["id"]}
        )
        require(closed.raise_for_status().json()["succeeded"] is True)


def pages(es, pit, term=None):
    body = _query(term, set(), BATCH) if term else {"version": True, "_source": True}
    body.update(pit=pit, size=BATCH, sort=["_shard_doc"], track_total_hits=True)
    total, seen, last = None, 0, -1
    while True:
        data = (
            es.post(es.base_url.join("../_search"), json=body).raise_for_status().json()
        )
        require(isinstance(data["pit_id"], str) and data["pit_id"])
        pit["id"] = data["pit_id"]
        complete_shards(data)
        require(data["timed_out"] is False and not data.get("terminated_early"))
        complete = data["hits"]["total"]
        if total is None:
            total = complete["value"]
            require(type(total) is int and total >= 0)
        require(complete == {"value": total, "relation": "eq"})
        hits = data["hits"]["hits"]
        require(isinstance(hits, list) and len(hits) <= BATCH)
        seen += len(hits)
        require(seen <= total)
        if not hits:
            require(seen == total)
            return
        for hit in hits:
            [position] = hit["sort"]
            require(
                type(position) is int and position > last and hit["_index"] == INDEX
            )
            last = position
        yield hits
        body["search_after"] = [last]


def reference(db):
    # Logstash의 외부 버전은 posts.version이 아니라 게시물 변경 Outbox의 event_seq다.
    latest = (
        select(EventOutbox.aggregate_id, func.max(EventOutbox.id).label("seq"))
        .where(
            EventOutbox.aggregate_type == "post",
            EventOutbox.schema_version == 2,
            EventOutbox.event_type.in_([f"post.{name}" for name in EVENTS]),
        )
        .group_by(EventOutbox.aggregate_id)
        .subquery()
    )
    rows = db.execute(
        select(
            Post.id, Post.author_id, Post.created_at, Post.status, latest.c.seq
        ).outerjoin(latest, latest.c.aggregate_id == Post.id)
    )
    return {str(row.id): row for row in rows}


def compare(db, es, pit):
    rows = reference(db)
    counts = Counter(row.status for row in rows.values())
    require(counts.keys() <= {*STATES, "ad"})
    indexed, errors = Counter(), Counter()
    seen, sources = set(), set()
    for page in pages(es, pit):
        # 본문은 현재 묶음의 공개 글만 읽고 보관하지 않는다.
        ids = [rows[h["_id"]].id for h in page if h["_id"] in rows]
        public = {
            doc["post_id"]: doc for doc in backfill.documents(db, Post.id.in_(ids))
        }
        for hit in page:
            key, source, version = hit["_id"], hit["_source"], hit["_version"]
            require(isinstance(key, str) and isinstance(source, dict))
            require(type(version) is int and 0 < version < 2**63)
            state = source.get("status")
            indexed[state if state in STATES else "other"] += 1
            row = rows.get(key)
            number = source.get("post_id")
            valid = type(number) is int and 0 < number < 2**64
            origin = rows.get(str(number)) if valid else None
            if key in seen or (valid and number in sources):
                errors["duplicate"] += 1
            seen.add(key)
            if valid:
                sources.add(number)
            if not valid or str(number) != key:
                errors["invalid_id"] += 1
            if (
                state != "active"
                or any(r and r.status != "active" for r in (row, origin))
            ) and source.keys() & {"title", "content"}:
                errors["private_text"] += 1
            if not row or row.status == "ad":
                errors["extra"] += 1
                continue
            expected = (
                public[row.id]
                if row.status == "active"
                else {
                    "post_id": row.id,
                    "author_id": row.author_id,
                    "created_at": row.created_at.isoformat(timespec="milliseconds")
                    + "Z",
                    "status": row.status,
                }
            )
            if source != expected or type(source.get("author_id")) is not int:
                errors["source"] += 1
            if row.seq is not None and row.seq != version:
                errors["version"] += 1

    for key in rows.keys() - seen:
        if rows[key].status in STATES:
            errors[f"missing_{rows[key].status}"] += 1
    queries = []
    for term in TERMS:
        expected = {
            str(i)
            for i in db.scalars(
                _posts_stmt(None, set(), term).with_only_columns(Post.id)
            )
        }
        found = [h["_id"] for page in pages(es, pit, term) for h in page]
        diff = len(expected.symmetric_difference(found))
        if diff or len(found) != len(set(found)):
            errors["query"] += 1
        queries.append({"db": len(expected), "es": len(found), "difference": diff})
    # 보존 기간이 지난 행과 실제 최초 버전 1은 남은 DB만으로 구별할 수 없다.
    unknown = sum(r.status in STATES and r.seq is None for r in rows.values())
    report = {
        "db": counts,
        "es": indexed,
        "errors": errors,
        "unknown_versions": unknown,
        "queries": queries,
    }
    if unknown or not any(q["db"] for q in queries):
        return report, 2
    return report, int(bool(errors))


def main():
    argparse.ArgumentParser(description=__doc__).parse_args()
    try:
        require(backfill.engine is not None)
        with (
            backfill.engine.connect() as conn,
            elasticsearch.connect(INDEX, timeout=30) as es,
        ):
            conn.execution_options(isolation_level="REPEATABLE READ")
            conn.exec_driver_sql(
                "START TRANSACTION WITH CONSISTENT SNAPSHOT, READ ONLY"
            )
            with Session(conn) as db, snapshot(es) as pit:
                report, code = compare(db, es, pit)
    except (
        httpx2.HTTPError,
        SQLAlchemyError,
        ValueError,
        RuntimeError,
        TypeError,
        KeyError,
        AttributeError,
        OSError,
    ):
        print("대조 미완료. 연결과 스냅샷, 매핑, 응답을 확인하세요.", file=sys.stderr)
        return 2
    print(json.dumps(report))
    return code


if __name__ == "__main__":
    sys.exit(main())
