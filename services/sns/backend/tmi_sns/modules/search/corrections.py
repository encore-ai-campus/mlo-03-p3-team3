"""사전의 한 방향 제안만 허용한다. 기존 검색어와 결과는 변경하지 않는다."""

from datetime import timedelta
from typing import Literal, TypedDict

from sqlalchemy import func, select
from sqlalchemy.orm import Session, aliased

from tmi_sns.core.config import settings
from tmi_sns.db.base import utcnow
from tmi_sns.modules.search.autocomplete import MIN_SEARCHERS, PRIVATE, hourly
from tmi_sns.modules.search.models import SearchKeyword
from tmi_sns.modules.search.service import normalize_query

Kind = Literal["typo", "spacing", "synonym"]


class Alternative(TypedDict):
    word: str
    kind: Kind


# 기존 버전은 고정한다. 변경 검토와 복구 절차는 docs/design/search-corrections.md 참고.
V1: dict[str, tuple[str, Kind]] = {
    "캠핑욤품": ("캠핑용품", "typo"),
    "벚꽃축재": ("벚꽃축제", "typo"),
    "겨울캠핑": ("겨울 캠핑", "spacing"),
}
V2: dict[str, tuple[str, Kind]] = {
    **V1,
    "카페추전": ("카페 추천", "typo"),
    "주말나들이": ("주말 나들이", "spacing"),
    "핸드폰": ("휴대폰", "synonym"),
    "노트북 컴퓨터": ("노트북", "synonym"),
}
VERSIONS = {"v1": V1, "v2": V2}


def alternatives(db: Session, raw: str) -> list[Alternative]:
    phrase = normalize_query(raw)
    dictionary = VERSIONS.get(settings.search_corrections_version)
    if not dictionary or phrase not in dictionary or PRIVATE.search(phrase):
        return []
    word, kind = dictionary[phrase]
    if word == phrase or PRIVATE.search(word):
        return []
    # 원문이 반려·제외된 경우에도 제안을 중단한다. 오타 자체는 사전에 없을 수 있다.
    source = aliased(SearchKeyword)
    denied = select(source.id).where(
        source.normalized == phrase, source.review_status.in_(("excluded", "rejected"))
    )
    end = utcnow().replace(minute=0, second=0, microsecond=0)
    visible = db.scalar(
        select(SearchKeyword.normalized)
        .join(hourly, hourly.c.keyword_id == SearchKeyword.id)
        .where(
            ~denied.exists(),
            SearchKeyword.normalized == word,
            SearchKeyword.review_status == "approved",
            hourly.c.bucket_start >= end - timedelta(hours=24),
            hourly.c.bucket_start < end,
        )
        .group_by(SearchKeyword.id, SearchKeyword.normalized)
        .having(
            func.max(hourly.c.unique_searchers) >= MIN_SEARCHERS, func.sum(hourly.c.searches) > 0
        )
    )
    # MariaDB 정렬 규칙상 같더라도 검토한 표기와 다르면 제안하지 않는다.
    return [Alternative(word=word, kind=kind)] if visible == word else []
