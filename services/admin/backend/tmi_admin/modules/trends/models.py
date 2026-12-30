from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import JSON, CheckConstraint, Numeric, String
from sqlalchemy.orm import Mapped, mapped_column

from tmi_admin.db.base import Base, BigId, UtcDateTime


class TrendTopic(Base):
    __tablename__ = "trend_topics"
    __table_args__ = {"schema": "tmi_admin"}

    id: Mapped[int] = mapped_column(BigId, primary_key=True)
    label: Mapped[str] = mapped_column(String(50))
    period_start: Mapped[date]
    period: Mapped[str] = mapped_column(String(20))
    keywords: Mapped[dict] = mapped_column(JSON)
    score: Mapped[Decimal] = mapped_column(Numeric(24, 10))
    search_to_post_ratio: Mapped[Decimal | None] = mapped_column(Numeric(24, 10))
    review_status: Mapped[str] = mapped_column(String(20), server_default="pending")
    reviewed_by: Mapped[int | None] = mapped_column(BigId)
    reviewed_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
    computed_at: Mapped[datetime] = mapped_column(UtcDateTime)


class ContentTagHourly(Base):
    __tablename__ = "content_tag_hourly"
    __table_args__ = (
        CheckConstraint(
            "(tag_id = 0 AND unique_authors = 0 AND posts = 0) OR "
            "(tag_id > 0 AND unique_authors >= 5 AND unique_authors <= posts)",
            name="ck_content_tag_counts",
        ),
        CheckConstraint("is_provisional IN (0, 1)", name="ck_content_tag_provisional"),
        CheckConstraint(
            "MINUTE(bucket_start) = 0 AND SECOND(bucket_start) = 0 "
            "AND MICROSECOND(bucket_start) = 0",
            name="ck_content_tag_hour",
        ).ddl_if(dialect=("mysql", "mariadb")),
        {"schema": "tmi_admin"},
    )

    bucket_start: Mapped[datetime] = mapped_column(UtcDateTime, primary_key=True)
    tag_id: Mapped[int] = mapped_column(BigId, primary_key=True)
    posts: Mapped[int] = mapped_column(BigId)
    unique_authors: Mapped[int] = mapped_column(BigId)
    computed_at: Mapped[datetime] = mapped_column(UtcDateTime)
    is_provisional: Mapped[bool]
