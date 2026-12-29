"""검색 1회와 그 결과의 증명. 계정이나 검색어를 토큰에 넣지 않고 서버 간에 검증한다."""

import hashlib
import hmac
import json
import time
from uuid import UUID

from tmi_sns.core.config import settings
from tmi_sns.modules.events.schemas import SearchResult
from tmi_sns.modules.search.schemas import SearchResponse, SearchTracking

LIFETIME = 30 * 60


def _sign(body: str, user_id: int | None, visit: UUID, query: str | None) -> str:
    # 광고와 키를 공유하되 서명 대상을 분리한다. 클릭에는 검색어를 전달하지 않는다.
    data = json.dumps(["search-v1", user_id, str(visit), query, body]).encode()
    return hmac.digest(settings.impression_signing_key.encode(), data, "sha256").hex()


def _read(value: str, user_id: int | None, visit: UUID, query: str | None, grace: int = 0):
    if not settings.impression_signing_key or len(value) > 600:
        return None
    body, _, signature = value.rpartition(".")
    if not hmac.compare_digest(signature.encode(), _sign(body, user_id, visit, query).encode()):
        return None
    parts = body.split(".")
    if int(parts[1]) + grace < time.time():
        return None
    return parts


def read_result(value: str, user_id: int | None, visit: UUID, grace: int) -> SearchResult | None:
    fields = _read(value, user_id, visit, None, grace)
    if not fields:
        return None
    search_id, _, scope, sort, kind, number, rank = fields
    # 행동 계약과 Spark BIGINT 범위를 벗어나면 이 클릭만 제외한다.
    if not 0 < int(number) < 2**63:
        return None
    return SearchResult(
        search_id=search_id,
        scope=scope,
        sort=sort,
        object_type=kind,
        object_id=int(number),
        rank=int(rank),
    )


def _cursor_key(cursor: str | None) -> str:
    # 인기순 커서는 길다. 이어 받을 때 검색 범위·순서·이전 페이지가 모두 맞아야 한다.
    return hashlib.sha256((cursor or "").encode()).hexdigest()


def track(
    page: SearchResponse,
    user_id: int | None,
    visit: UUID | None,
    context: str | None,
    sort: str,
    cursor: str | None,
    users: list[int],
    tags: list[int],
) -> str | None:
    """반환값은 남길 행동이다. 증명이 없거나 만료된 후속 요청도 조회 자체는 허용한다."""
    if not visit or not settings.impression_signing_key:
        return "start" if context is None and not cursor else None

    expires = int(time.time()) + LIFETIME
    offset = 0
    action = "start"
    if context is not None:
        previous = _read(context, user_id, visit, page.q)
        if not previous:
            return None
        original, expiry, old_scope, old_sort, count, next_key = previous
        expires = int(expiry)
        if cursor:
            if (page.scope, sort, _cursor_key(cursor)) != (old_scope, old_sort, next_key):
                return None
            offset = int(count)
            action = None
        elif old_scope != page.scope:
            action = "scope"
        elif old_sort != sort:
            action = "sort"
        else:
            action = None
        page.search_id = original
    elif cursor:
        return None

    prefix = f"{page.search_id}.{expires}.{page.scope}.{sort}"

    def proofs(kind, ids):
        result = []
        for rank, number in enumerate(ids, offset + 1):
            body = f"{prefix}.{kind}.{number}.{rank}"
            result.append(f"{body}.{_sign(body, user_id, visit, None)}")
        return result

    posts = page.sections.posts if page.sections else page.items if page.scope == "posts" else []
    body = f"{prefix}.{offset + len(page.items)}.{_cursor_key(page.next_cursor)}"
    page.tracking = SearchTracking(
        context=f"{body}.{_sign(body, user_id, visit, page.q)}",
        posts=proofs("post", [post.id for post in posts]),
        users=proofs("user", users),
        tags=proofs("tag", tags),
    )
    return action
