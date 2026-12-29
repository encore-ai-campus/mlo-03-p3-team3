"""Spark가 발행한 검색 품질·순위 집계의 읽기 모델."""

from datetime import datetime

from sqlalchemy import CheckConstraint
from sqlalchemy.orm import Mapped, mapped_column

from tmi_admin.db.base import Base, BigId, UtcDateTime


class SearchQualityHourly(Base):
    __tablename__ = "search_quality_hourly"
    __table_args__ = (
        CheckConstraint("keyword_id > 0 AND searches > 0", name="ck_search_quality_key"),
        CheckConstraint(
            "zero_results + clicked_searches <= searches", name="ck_search_quality_results"
        ),
        CheckConstraint(
            "reacted_searches <= clicked_searches AND clicked_searches <= clicks",
            name="ck_search_quality_clicks",
        ),
        CheckConstraint("is_provisional IN (0, 1)", name="ck_search_quality_provisional"),
        {"schema": "tmi_admin"},
    )

    bucket_start: Mapped[datetime] = mapped_column(UtcDateTime, primary_key=True)
    keyword_id: Mapped[int] = mapped_column(BigId, primary_key=True)
    searches: Mapped[int] = mapped_column(BigId)
    zero_results: Mapped[int] = mapped_column(BigId)
    clicks: Mapped[int] = mapped_column(BigId)
    clicked_searches: Mapped[int] = mapped_column(BigId)
    reacted_searches: Mapped[int] = mapped_column(BigId)
    is_provisional: Mapped[bool]
    computed_at: Mapped[datetime] = mapped_column(UtcDateTime)


class SearchRankHourly(Base):
    """회원·단어별 분당 1회로 제한한 순위. 검색어 0은 처리된 시간의 표지다."""

    __tablename__ = "search_rank_hourly"
    __table_args__ = (
        CheckConstraint(
            "(keyword_id = 0 AND unique_searchers = 0 AND searches = 0) OR "
            "(keyword_id > 0 AND unique_searchers >= 1 AND unique_searchers <= searches)",
            name="ck_search_rank_counts",
        ),
        CheckConstraint("is_provisional IN (0, 1)", name="ck_search_rank_provisional"),
        CheckConstraint(
            "MINUTE(bucket_start) = 0 AND SECOND(bucket_start) = 0 "
            "AND MICROSECOND(bucket_start) = 0",
            name="ck_search_rank_hour",
        ).ddl_if(dialect=("mysql", "mariadb")),
        {"schema": "tmi_admin"},
    )

    bucket_start: Mapped[datetime] = mapped_column(UtcDateTime, primary_key=True)
    keyword_id: Mapped[int] = mapped_column(BigId, primary_key=True)
    searches: Mapped[int] = mapped_column(BigId)
    unique_searchers: Mapped[int] = mapped_column(BigId)
    computed_at: Mapped[datetime] = mapped_column(UtcDateTime)
    is_provisional: Mapped[bool]
