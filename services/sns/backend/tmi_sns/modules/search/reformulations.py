"""개인 이력 없이 전날 같은 방향으로 바꿔 찾은 공개 검색어를 추천한다."""

import unicodedata
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session, aliased

from tmi_sns.db.base import utcnow
from tmi_sns.modules.search.autocomplete import MIN_SEARCHERS, PRIVATE
from tmi_sns.modules.search.models import SearchKeyword, SearchReformulationDaily
from tmi_sns.modules.search.service import normalize_query

KST = timedelta(hours=9)
LIMIT = 3


def public(word: str) -> bool:
    term = unicodedata.normalize("NFKC", word).strip()
    return bool(term and not term.startswith("#") and not PRIVATE.search(term))


def suggestions(db: Session, raw: str) -> list[str]:
    word = normalize_query(raw)
    if not public(word):
        return []
    day = (utcnow() + KST).date() - timedelta(days=1)
    pair = SearchReformulationDaily
    source, target = aliased(SearchKeyword), aliased(SearchKeyword)
    stmt = (
        select(source.normalized, target.normalized)
        .select_from(pair)
        .join(source, source.id == pair.keyword_id)
        .join(target, target.id == pair.requery_keyword_id)
        .where(
            pair.day == day,
            source.normalized == word,
            source.review_status == "approved",
            target.review_status == "approved",
            pair.unique_searchers >= MIN_SEARCHERS,
            pair.keyword_id != pair.requery_keyword_id,
        )
        .order_by(pair.unique_searchers.desc(), pair.requery_keyword_id)
    )
    items = []
    try:
        for original, term in db.execute(stmt):
            # 대소문자·악센트를 무시하는 DB 정렬 규칙과 전각 개인정보 표현도 확인한다.
            if original == word and term != word and public(term):
                items.append(term)
                if len(items) == LIMIT:
                    break
    except DBAPIError:
        # 마이그레이션이나 조회 권한이 준비되지 않아도 무결과 화면과 공개 태그는 유지한다.
        return []
    return items
