"""승인된 검색어 사전과 시간별 집계만 읽는다. 조회를 검색으로 기록하지 않는다."""

import re
from datetime import timedelta

from sqlalchemy import column, func, select, table
from sqlalchemy.orm import Session

from tmi_sns.db.base import utcnow
from tmi_sns.modules.search.models import SearchKeyword
from tmi_sns.modules.search.service import normalize_query

# 관리자 검색어 심사(#452)와 같은 규칙을 이미 승인된 검색어에도 적용한다.
PRIVATE = re.compile(r"(?i)\d(?:[\s()._/‐‑‒–—―−-]*\d){6}|@|https?:|www\.")
MIN_SEARCHERS = 5
MAX_SUGGESTIONS = 5
hourly = table(
    "search_hourly",
    column("bucket_start"),
    column("keyword_id"),
    column("searches"),
    column("unique_searchers"),
    schema="tmi_admin",
)


def suggestions(db: Session, raw: str) -> list[str]:
    prefix = normalize_query(raw)
    if PRIVATE.search(prefix):
        return []
    end = utcnow().replace(minute=0, second=0, microsecond=0)
    word = SearchKeyword.normalized
    volume = func.sum(hourly.c.searches)
    # 여러 시간에 같은 사람이 포함될 수 있어 시간별 고유 인원을 합산하지 않는다.
    peak = func.max(hourly.c.unique_searchers)
    stmt = (
        select(word)
        .join(hourly, hourly.c.keyword_id == SearchKeyword.id)
        .where(
            SearchKeyword.review_status == "approved",
            word.startswith(prefix, autoescape=True),
            ~word.regexp_match(PRIVATE.pattern),
            hourly.c.bucket_start >= end - timedelta(hours=24),
            hourly.c.bucket_start < end,
        )
        .group_by(SearchKeyword.id, word)
        .having(peak >= MIN_SEARCHERS, volume > 0)
        .order_by(volume.desc(), peak.desc(), word)
        .limit(MAX_SUGGESTIONS)
    )
    return list(db.scalars(stmt))
