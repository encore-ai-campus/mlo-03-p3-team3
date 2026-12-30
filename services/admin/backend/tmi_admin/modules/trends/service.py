"""검색어 심사와 별개로 날짜별 글감만 심사한다."""

import re
import unicodedata
from datetime import date, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from tmi_admin.core.errors import AppError, not_found
from tmi_admin.db.base import utcnow
from tmi_admin.modules.accounts.models import User
from tmi_admin.modules.admin.actions.service import audit, conflict
from tmi_admin.modules.search.models import SearchKeyword
from tmi_admin.modules.trends.models import TrendTopic
from tmi_admin.modules.trends.schemas import TopicReview

PRIVATE = re.compile(r"(?i)\d(?:[\s()._/‐‑‒–—―−-]*\d){6}|@|https?:|www\.")


def stamp(at: datetime | None) -> str | None:
    return at.isoformat(timespec="milliseconds") + "Z" if at else None


def visible():
    # 사전에서 제외한 말은 다음 배치를 기다리지 않고 조회와 심사 모두에서 뺀다.
    return (
        select(TrendTopic, SearchKeyword.normalized)
        .join(SearchKeyword, SearchKeyword.id == TrendTopic.keywords["keyword_id"].as_integer())
        .where(
            TrendTopic.period == "day",
            TrendTopic.keywords["source"].as_string() == "keyword_gap_daily",
            TrendTopic.keywords["active"].as_integer() == 1,
            SearchKeyword.review_status == "approved",
            SearchKeyword.normalized == TrendTopic.label,
        )
    )


def safe(topic: TrendTopic, word: str) -> bool:
    return topic.label == word and not PRIVATE.search(unicodedata.normalize("NFKC", word))


def describe(topic: TrendTopic, metrics: bool) -> dict:
    values = topic.keywords
    item = {
        "id": topic.id,
        "term": topic.label,
        "review_status": topic.review_status,
        "reviewed_at": stamp(topic.reviewed_at),
        "computed_at": stamp(topic.computed_at),
        "content_state": values["content_state"],
    }
    if metrics:
        known = values["content_state"] in ("available", "empty")
        item.update(
            searches=values["search_count"],
            posts=values["post_count"] if known else None,
            search_to_post_ratio=float(topic.search_to_post_ratio)
            if values["content_state"] == "available" and topic.search_to_post_ratio is not None
            else None,
            growth_rate=float(values["growth_rate"])
            if values.get("growth_verified") is True and values.get("growth_rate") is not None
            else None,
            zero_rate=float(values["zero_rate"]) if values["zero_rate"] is not None else None,
        )
    return item


def list_topics(db: Session, day: date | None, limit: int, metrics: bool) -> dict:
    today = (utcnow() + timedelta(hours=9)).date()
    day = day or today - timedelta(days=1)
    if day >= today:
        raise AppError(422, "VALIDATION_ERROR", "한국 시간으로 어제까지 조회할 수 있습니다.")
    stmt = (
        visible()
        .where(TrendTopic.period_start == day)
        .order_by(
            TrendTopic.score.desc(),
            TrendTopic.keywords["search_count"].as_integer().desc(),
            TrendTopic.keywords["keyword_id"].as_integer(),
        )
        .limit(limit)
    )
    return {
        "day": day,
        "items": [describe(row, metrics) for row, word in db.execute(stmt) if safe(row, word)],
    }


def review(db: Session, actor: User, topic_id: int, payload: TopicReview) -> dict:
    found = db.execute(visible().where(TrendTopic.id == topic_id).with_for_update()).one_or_none()
    if found is None or not safe(*found):
        raise not_found()
    row, _ = found
    if (
        row.review_status != payload.expected_status
        or stamp(row.reviewed_at) != payload.expected_reviewed_at
        or stamp(row.computed_at) != payload.expected_computed_at
        or row.review_status == payload.review_status
    ):
        raise conflict()
    if payload.review_status == "approved" and row.keywords["content_state"] not in (
        "empty",
        "available",
    ):
        raise AppError(
            422, "VALIDATION_ERROR", "공개 글 수를 확인할 수 없는 주제는 보류만 가능합니다."
        )
    if PRIVATE.search(unicodedata.normalize("NFKC", payload.reason)):
        raise AppError(422, "VALIDATION_ERROR", "사유에서 연락처와 주소를 빼 주세요.")

    before = {"review_status": row.review_status}
    row.review_status = payload.review_status
    row.reviewed_by = actor.id
    now = utcnow()
    row.reviewed_at = (
        max(now, row.reviewed_at + timedelta(milliseconds=1)) if row.reviewed_at else now
    )
    audit(
        db,
        actor,
        "topic.review",
        "trend_topic",
        row.id,
        before,
        {"review_status": row.review_status},
        payload.reason,
    )
    result = describe(row, metrics=False)
    db.commit()
    return result
