"""시간별 검색 순위의 처리 표지와 현재 검색어 공개 상태를 확인한다."""

import unicodedata
from itertools import groupby
from operator import itemgetter

from sqlalchemy import and_, select
from sqlalchemy.exc import DBAPIError

from tmi_admin.modules.analytics.models import SearchRankHourly as Rank
from tmi_admin.modules.search.models import SearchKeyword
from tmi_admin.modules.search.service import PRIVATE


def missing_table(exc: DBAPIError) -> bool:
    """순위 표 미설치만 허용한다. 권한 문제나 검색어 사전 장애는 숨기지 않는다."""
    reason = str(exc.orig).lower()
    return Rank.__tablename__ in reason and (
        exc.orig.args[:1] == (1146,) or "no such table:" in reason
    )


def initialized(db) -> bool:
    return db.scalar(select(Rank.keyword_id).limit(1)) is not None


def read(db, start, end):
    """UTC 정각 [start, end). 처리 완료 시각마다 0번 표지를 포함한다."""
    query = (
        select(
            Rank.bucket_start,
            Rank.keyword_id,
            Rank.searches,
            Rank.unique_searchers,
            Rank.computed_at,
            Rank.is_provisional,
            SearchKeyword.normalized.label("word"),
        )
        .outerjoin(
            SearchKeyword,
            and_(SearchKeyword.id == Rank.keyword_id, SearchKeyword.review_status == "approved"),
        )
        .where(
            Rank.bucket_start >= start,
            Rank.bucket_start < end,
        )
        .order_by(Rank.bucket_start, Rank.keyword_id)
    )
    try:
        rows = db.execute(query).mappings()
    except DBAPIError as exc:
        if missing_table(exc):
            return None
        raise
    # 미승인 행도 처리 표지와 같은 발행인지 확인한 뒤 제외한다.
    result = []
    version = itemgetter("computed_at", "is_provisional")
    for _, group in groupby(rows, key=itemgetter("bucket_start")):
        marker, *entries = group
        if marker["keyword_id"] != 0 or any(version(row) != version(marker) for row in entries):
            continue
        result.append(dict(marker))
        for row in entries:
            if row["word"] and not PRIVATE.search(unicodedata.normalize("NFKC", row["word"])):
                result.append(dict(row))
    return result
