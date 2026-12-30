"""제목·본문 검색 후보 조회. 원문과 공개 여부는 MariaDB에서 재확인한다."""

from datetime import datetime, timedelta

import httpx2
from sqlalchemy.orm import Session

from tmi_sns.core.errors import service_unavailable
from tmi_sns.core.pagination import decode_cursor, invalid_cursor
from tmi_sns.modules.posts.models import Post
from tmi_sns.modules.search import failover

_EPOCH = datetime(1970, 1, 1)
# 동기화가 크게 밀렸을 때 검색 한 건이 인덱스 전체를 순회하지 않도록 제한한다.
_MAX_BATCHES = 5


def _query(q: str, hidden: set[int], size: int) -> dict:
    filters = {
        "filter": [
            {"term": {"status": "active"}},
            {
                "bool": {
                    "should": [
                        {"match_phrase": {field: {"query": q, "slop": 0}}}
                        for field in ("title", "content")
                    ],
                    "minimum_should_match": 1,
                }
            },
        ]
    }
    if hidden:
        filters["must_not"] = [{"terms": {"author_id": sorted(hidden)}}]
    return {
        "size": size,
        "_source": False,
        "track_total_hits": False,
        "query": {"bool": filters},
        "sort": [{"created_at": "desc"}, {"post_id": "desc"}],
    }


def _fetch(client: httpx2.Client, body: dict) -> list[int]:
    try:
        response = client.post("_search", json=body)
        response.raise_for_status()
        data = response.json()
        if data["timed_out"] is not False:
            raise failover.Unavailable("timeout")
        if data["_shards"]["failed"] != 0:
            raise failover.Unavailable("partial")
        hits = data["hits"]["hits"]
        if not isinstance(hits, list) or len(hits) > body["size"]:
            raise failover.Unavailable("invalid")
        ids = []
        previous = body.get("search_after")
        for hit in hits:
            stamp, sort_id = hit["sort"]
            post_id = int(sort_id)
            if (
                type(stamp) is not int
                or not 0 < post_id < 2**64
                or hit["_id"] != str(post_id)
                or (previous and (stamp, post_id) >= (previous[0], int(previous[1])))
            ):
                raise failover.Unavailable("invalid")
            previous = hit["sort"]
            ids.append(post_id)
        if hits:
            body["search_after"] = hits[-1]["sort"]
        return ids
    except httpx2.TimeoutException:
        raise failover.Unavailable("timeout") from None
    except httpx2.TransportError:
        raise failover.Unavailable("connection") from None
    except httpx2.HTTPStatusError as exc:
        if exc.response.status_code < 500 and exc.response.status_code not in (408, 429):
            failover.note("rejected")
            raise service_unavailable() from None
        raise failover.Unavailable("http") from None
    except (httpx2.HTTPError, ValueError, KeyError, TypeError, OverflowError):
        # ES 응답 본문에는 쿼리와 원문이 포함될 수 있다.
        raise failover.Unavailable("invalid") from None


def verified_rows(
    client: httpx2.Client,
    db: Session,
    stmt,
    q: str,
    hidden: set[int],
    size: int,
    cursor: str | None = None,
) -> list:
    body = _query(q, hidden, size)
    if cursor is not None:
        created_at, post_id = decode_cursor(cursor)
        if not 0 < post_id < 2**64:
            raise invalid_cursor()
        body["search_after"] = [(created_at - _EPOCH) // timedelta(milliseconds=1), post_id]

    gate = failover.circuit(client)
    token = gate.enter()
    if token is None:
        failover.note("blocked")
        return failover.fallback(db, stmt, size, cursor)
    reason = None
    try:
        return _verified(client, db, stmt, body, size)
    except failover.Unavailable as exc:
        reason = str(exc)
        failover.note(reason)
    finally:
        gate.finish(token, reason)
    return failover.fallback(db, stmt, size, cursor)


def _verified(client, db, stmt, body, size):
    rows = []
    for _ in range(_MAX_BATCHES):
        ids = _fetch(client, body)
        if not ids:
            return rows
        # stmt는 공개·차단·LIKE 조건을 포함한다. 수정 전 검색어도 여기서 제외한다.
        found = {r.id: r for r in db.execute(stmt.where(Post.id.in_(ids)))}
        rows.extend(found[i] for i in ids if i in found)
        if len(rows) >= size or len(ids) < body["size"]:
            return rows[:size]
        # 작은 페이지에서 오래된 문서를 만났을 때도 한 번에 충분한 후보를 보충한다.
        body["size"] = max(size, 100)
    raise service_unavailable()
