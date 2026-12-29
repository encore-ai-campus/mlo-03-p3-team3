"""글쓰기용 공개 주제. 관리자 심사 결과만 읽으며 주제의 검토 이력은 반환하지 않는다."""

import unicodedata
from datetime import timedelta

from sqlalchemy import JSON, Column, Date, MetaData, Numeric, String, Table, func, select
from sqlalchemy.orm import Session

from tmi_sns.db.base import BigId, UtcDateTime, utcnow
from tmi_sns.modules.search.autocomplete import MIN_SEARCHERS, PRIVATE
from tmi_sns.modules.search.models import SearchKeyword
from tmi_sns.modules.search.schemas import TrendTopic, TrendTopicsResponse

# SNS Base의 생성 대상에 넣지 않는다. 운영에서 읽는 열만 선언한다.
topics = Table(
    "trend_topics",
    MetaData(),
    Column("id", BigId),
    Column("period", String),
    Column("period_start", Date),
    Column("score", Numeric),
    Column("review_status", String),
    Column("keywords", JSON),
    Column("label", String),
    Column("computed_at", UtcDateTime),
    schema="tmi_admin",
)


def public_topics(db: Session, days: int, topic_id: int | None = None) -> TrendTopicsResponse:
    today = (utcnow() + timedelta(hours=9)).date()
    c = topics.c
    data = c.keywords
    key = data["keyword_id"].as_integer()
    # 보류·비활성화된 최신 행 때문에 이전 승인이 다시 살아나지 않도록 순서를 먼저 정한다.
    latest = (
        select(
            c.id,
            func.row_number()
            .over(partition_by=key, order_by=(c.period_start.desc(), c.id.desc()))
            .label("position"),
        )
        .where(
            c.period == "day",
            c.period_start >= today - timedelta(days=days),
            c.period_start < today,
            data["source"].as_string() == "keyword_gap_daily",
        )
        .subquery()
    )
    stmt = (
        select(
            c.id,
            c.label,
            c.computed_at,
            data["post_count"].as_integer().label("posts"),
            SearchKeyword.normalized,
        )
        .select_from(
            topics.join(latest, c.id == latest.c.id).join(SearchKeyword, key == SearchKeyword.id)
        )
        .where(
            latest.c.position == 1,
            c.review_status == "approved",
            data["active"].as_integer() == 1,
            SearchKeyword.review_status == "approved",
            c.label == SearchKeyword.normalized,
            data["search_count"].as_integer() >= MIN_SEARCHERS,
            data["content_state"].as_string().in_(["available", "empty"]),
            data["post_count"].as_integer() >= 0,
        )
        .order_by(c.score.desc(), c.period_start.desc(), c.id.asc())
    )
    if topic_id is not None:
        stmt = stmt.where(c.id == topic_id)
    items = []
    timestamps = []
    for row in db.execute(stmt):
        # MariaDB의 대소문자·악센트 무시 비교 뒤 사전 원본과 한 번 더 맞춘다.
        if (
            not row.label.strip()
            or row.label != row.normalized
            or PRIVATE.search(unicodedata.normalize("NFKC", row.label))
        ):
            continue
        items.append(
            TrendTopic(id=row.id, label=row.label, keywords=[row.label], post_count=row.posts)
        )
        timestamps.append(row.computed_at)
        if len(items) == 5:
            break
    return TrendTopicsResponse(items=items, computed_at=max(timestamps, default=None))
