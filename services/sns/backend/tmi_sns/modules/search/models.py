from datetime import date, datetime

from sqlalchemy import CheckConstraint, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column

from tmi_sns.db.base import Base, BigId, UtcDateTime, utcnow


class SearchKeyword(Base):
    """검색어 사전 (ERD §5).

    회원과 연결하지 않고, 원문 검색어도 저장하지 않는다.
    """

    __tablename__ = "search_keywords"

    id: Mapped[int] = mapped_column(BigId, primary_key=True)
    normalized: Mapped[str] = mapped_column(String(50), unique=True)
    review_status: Mapped[str] = mapped_column(String(20), default="pending")
    reviewed_by: Mapped[int | None] = mapped_column(BigId, ForeignKey("users.id"), default=None)
    reviewed_at: Mapped[datetime | None] = mapped_column(UtcDateTime, default=None)
    first_seen_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)


class SearchReformulationDaily(Base):
    """Spark가 매일 교체하는 검색어 쌍. SNS에서는 조회만 한다."""

    __tablename__ = "search_reformulations_daily"
    __table_args__ = (
        CheckConstraint(
            "keyword_id > 0 AND requery_keyword_id > 0", name="ck_search_reformulations_ids"
        ),
        CheckConstraint(
            "keyword_id <> requery_keyword_id", name="ck_search_reformulations_distinct"
        ),
        CheckConstraint("unique_searchers >= 5", name="ck_search_reformulations_minimum"),
        {"schema": "tmi_admin"},
    )

    day: Mapped[date] = mapped_column(primary_key=True)
    keyword_id: Mapped[int] = mapped_column(BigId, primary_key=True)
    requery_keyword_id: Mapped[int] = mapped_column(BigId, primary_key=True)
    unique_searchers: Mapped[int]
    computed_at: Mapped[datetime] = mapped_column(UtcDateTime)
