"""회원·태그 후보만 ES에서 찾는다. 공개 조건, 정렬, 건수와 커서는 DB에서 결정한다."""

import logging
import re

import httpx2

from tmi_sns.core.config import settings

MAX_CANDIDATES = 500
logger = logging.getLogger("app.search")


def candidates(es: httpx2.Client | None, kind: str, term: str) -> list[int] | None:
    """후보 전부를 확인하지 못하면 기존 SQL을 쓴다. 잘린 전역 순위로 개인별 순위를 만들지 않는다."""
    if es is None or not settings.search_directory_enabled or len(term) < 2:
        return None
    if kind == "user":
        # unicode_ci와 단순 소문자 변환의 차이를 SQL에서 확인한다.
        if not re.fullmatch(r"[ -~가-힣]+", term):
            return None
        match = {
            "bool": {
                "should": [
                    {"prefix": {"handle": term}},
                    {"match_phrase": {"nickname": term}},
                    {"term": {"check_collation": True}},
                ],
                "minimum_should_match": 1,
            }
        }
    else:
        match = {"prefix": {"tag": term}}
    body = {
        "size": MAX_CANDIDATES,
        "_source": False,
        "track_total_hits": MAX_CANDIDATES + 1,
        "query": {"bool": {"filter": [{"term": {"kind": kind}}, match]}},
        "sort": ["_doc"],
    }
    # 게시물 클라이언트의 연결 풀과 인증을 재사용한다. 주소와 별칭은 입력값으로 받지 않는다.
    url = es.base_url.join("../tmi-directory/_search")
    try:
        data = es.post(url, json=body).raise_for_status().json()
        hits = data["hits"]["hits"]
        if (
            not isinstance(hits, list)
            or data.get("terminated_early")
            or data["timed_out"] is not False
            or data["_shards"]["failed"] != 0
            or data["hits"]["total"] != {"value": len(hits), "relation": "eq"}
            or len(hits) > MAX_CANDIDATES
        ):
            return None
        ids = [int(hit["_id"].removeprefix(f"{kind}:")) for hit in hits]
        if len(ids) != len(set(ids)) or any(
            hit["_id"] != f"{kind}:{i}" or not 0 < i < 2**64
            for hit, i in zip(hits, ids, strict=True)
        ):
            return None
        return ids
    except (httpx2.HTTPError, ValueError, KeyError, TypeError, AttributeError):
        logger.warning("검색 후보 조회 실패. 기존 DB 경로를 사용합니다. 범위=%s", kind)
        return None
