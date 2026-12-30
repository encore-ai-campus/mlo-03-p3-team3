"""노출 심사에는 검색어 사전만 사용한다. 회원별 검색 기록은 조회하지 않는다."""

import re
import unicodedata
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from tmi_admin.core.errors import AppError, not_found
from tmi_admin.core.pagination import older_than, split_page
from tmi_admin.db.base import utcnow
from tmi_admin.modules.accounts.models import User
from tmi_admin.modules.admin.actions.service import audit, conflict
from tmi_admin.modules.admin.service import timestamp
from tmi_admin.modules.search.models import SearchKeyword
from tmi_admin.modules.search.schemas import KeywordReview, ReviewStatus

# 심사 목록과 부분 검색에서 같은 규칙을 쓴다. 숫자 사이의 괄호·공백·대시도 고려한다.
PRIVATE = re.compile(r"(?i)\d(?:[\s()._/‐‑‒–—―−-]*\d){6}|@|https?:|www\.")


def describe(row: SearchKeyword) -> dict:
    masked = bool(PRIVATE.search(row.normalized))
    return {
        "id": row.id,
        "word": "개인정보 의심 · 가림" if masked else row.normalized,
        "masked": masked,
        "review_status": row.review_status,
        "first_seen_at": timestamp(row.first_seen_at),
        "reviewed_at": row.reviewed_at.isoformat(timespec="milliseconds") + "Z"
        if row.reviewed_at
        else None,
    }


def keywords(db: Session, limit: int, cursor: str | None, q: str, status: ReviewStatus | None):
    stmt = select(SearchKeyword)
    if status:
        stmt = stmt.where(SearchKeyword.review_status == status)
    term = " ".join(unicodedata.normalize("NFKC", q).lower().split())
    if term:
        if PRIVATE.search(term):
            raise AppError(422, "VALIDATION_ERROR", "검색 조건에 연락처나 주소를 입력하지 마세요.")
        # 부분 검색으로 가린 문자열을 유추할 수 없도록 후보에서 먼저 뺀다.
        stmt = stmt.where(
            ~SearchKeyword.normalized.regexp_match(PRIVATE.pattern),
            SearchKeyword.normalized.contains(term, autoescape=True),
        )
    seen, key = SearchKeyword.first_seen_at, SearchKeyword.id
    condition = older_than(seen, key, cursor)
    if condition is not None:
        stmt = stmt.where(condition)
    rows = list(db.scalars(stmt.order_by(seen.desc(), key.desc()).limit(limit + 1)))
    page, token = split_page(rows, limit, lambda row: (row.first_seen_at, row.id))
    return {"items": [describe(row) for row in page], "next_cursor": token}


def review(db: Session, actor: User, keyword_id: int, payload: KeywordReview) -> dict:
    row = db.get(SearchKeyword, keyword_id, with_for_update=True, populate_existing=True)
    if row is None:
        raise not_found()
    current = describe(row)
    if (
        payload.expected_status != row.review_status
        or payload.expected_reviewed_at != current["reviewed_at"]
        or payload.review_status == row.review_status
    ):
        raise conflict()
    if current["masked"] and payload.review_status == "approved":
        raise AppError(422, "VALIDATION_ERROR", "개인정보가 의심되는 검색어는 승인할 수 없습니다.")
    if PRIVATE.search(unicodedata.normalize("NFKC", payload.reason)):
        raise AppError(422, "VALIDATION_ERROR", "심사 사유에서 연락처 또는 주소를 빼 주세요.")

    before = {"review_status": row.review_status}
    row.review_status = payload.review_status
    row.reviewed_by = actor.id
    # 같은 밀리초에 상태가 다시 바뀌더라도 이전 화면에서 보낸 요청을 거절한다.
    now = utcnow()
    row.reviewed_at = (
        max(now, row.reviewed_at + timedelta(milliseconds=1)) if row.reviewed_at else now
    )
    audit(
        db,
        actor,
        "keyword.review",
        "search_keyword",
        row.id,
        before,
        {"review_status": row.review_status},
        payload.reason,
    )
    result = describe(row)
    db.commit()
    return result
