"""관리자 작성자 게시·심사 모델 (ERD §10.3)."""

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    CHAR,
    JSON,
    BigInteger,
    CheckConstraint,
    ForeignKey,
    Index,
    Numeric,
    SmallInteger,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects import mysql
from sqlalchemy.orm import Mapped, mapped_column

from tmi_admin.db.base import Base, BigId, UtcDateTime

ADMIN = {
    "schema": "tmi_admin",
    "mysql_engine": "InnoDB",
    "mysql_charset": "utf8mb4",
    "mysql_collate": "utf8mb4_unicode_ci",
}
MYSQL = ("mysql", "mariadb")
UnsignedSmall = SmallInteger().with_variant(mysql.SMALLINT(unsigned=True), *MYSQL)
UnsignedTiny = SmallInteger().with_variant(mysql.TINYINT(unsigned=True), *MYSQL)


def ascii_string(size: int, *, binary: bool = False, fixed: bool = False):
    collation = "ascii_bin" if binary else None
    scalar, maria = (CHAR, mysql.CHAR) if fixed else (String, mysql.VARCHAR)
    return scalar(size).with_variant(maria(size, charset="ascii", collation=collation), *MYSQL)


def monday_check(table: str):
    return CheckConstraint("WEEKDAY(week_start) = 0", name=f"ck_creator_{table}_week").ddl_if(
        dialect=MYSQL
    )


class CreatorPublication(Base):
    __tablename__ = "creator_weekly_publications"
    __table_args__ = (
        monday_check("publication"),
        CheckConstraint("publication_id > 0", name="ck_creator_publication_id"),
        CheckConstraint("is_final IN (0, 1)", name="ck_creator_publication_final"),
        CheckConstraint(
            "source_fingerprint REGEXP '^[0-9a-f]{64}$'", name="ck_creator_publication_fingerprint"
        ).ddl_if(dialect=MYSQL),
        CheckConstraint(
            "JSON_TYPE(quality_warning) = 'ARRAY'", name="ck_creator_publication_warning"
        ).ddl_if(dialect=MYSQL),
        ADMIN,
    )

    week_start: Mapped[date] = mapped_column(primary_key=True)
    publication_id: Mapped[int] = mapped_column(BigId)
    metric_version: Mapped[str] = mapped_column(ascii_string(32))
    is_final: Mapped[bool]
    computed_at: Mapped[datetime] = mapped_column(UtcDateTime)
    published_at: Mapped[datetime] = mapped_column(UtcDateTime)
    row_count: Mapped[int] = mapped_column(BigId)
    source_fingerprint: Mapped[str] = mapped_column(ascii_string(64, binary=True, fixed=True))
    quality_warning: Mapped[list[dict]] = mapped_column(JSON)


class CreatorWeek(Base):
    __tablename__ = "creator_weekly"

    week_start: Mapped[date] = mapped_column(
        ForeignKey(
            "tmi_admin.creator_weekly_publications.week_start",
            name="fk_creator_weekly_publication",
            ondelete="RESTRICT",
        ),
        primary_key=True,
    )
    author_id: Mapped[int] = mapped_column(BigId, primary_key=True)
    post_count: Mapped[int] = mapped_column(BigId)
    hidden_post_count: Mapped[int] = mapped_column(BigId)
    received_exposure_count: Mapped[int] = mapped_column(BigId)
    received_view_count: Mapped[int] = mapped_column(BigId)
    viewer_count: Mapped[int] = mapped_column(BigId)
    received_like_count: Mapped[int] = mapped_column(BigId)
    received_bookmark_count: Mapped[int] = mapped_column(BigId)
    received_comment_count: Mapped[int] = mapped_column(BigId)
    received_follow_count: Mapped[int] = mapped_column(BigId)
    follower_count: Mapped[int | None] = mapped_column(BigId)
    lost_follower_count: Mapped[int | None] = mapped_column(BigId)
    follower_net: Mapped[int | None] = mapped_column(BigInteger)
    engagement_rate: Mapped[Decimal | None] = mapped_column(Numeric(7, 4))
    engagement_change_ratio: Mapped[Decimal | None] = mapped_column(Numeric(7, 4))
    engagement_up_streak_weeks: Mapped[int] = mapped_column(UnsignedSmall)
    active_week_count_8w: Mapped[int] = mapped_column(UnsignedTiny)
    history_week_count: Mapped[int] = mapped_column(UnsignedTiny)
    sanction_count: Mapped[int | None] = mapped_column(BigId)
    is_suspended: Mapped[bool | None]
    is_virtual: Mapped[bool | None]

    __table_args__ = (
        monday_check("weekly"),
        CheckConstraint("author_id > 0", name="ck_creator_weekly_author"),
        CheckConstraint(
            "(lost_follower_count IS NULL AND follower_net IS NULL) OR "
            "(lost_follower_count IS NOT NULL AND follower_net IS NOT NULL AND "
            "follower_net = CAST(received_follow_count AS DECIMAL(21,0)) - lost_follower_count)",
            name="ck_creator_weekly_net",
        ),
        CheckConstraint(
            "(engagement_rate IS NULL OR (engagement_rate >= 0 "
            "AND received_exposure_count >= 100)) "
            "AND (engagement_change_ratio IS NULL OR engagement_change_ratio >= 0)",
            name="ck_creator_weekly_rates",
        ),
        CheckConstraint(
            "active_week_count_8w <= history_week_count AND history_week_count <= 8",
            name="ck_creator_weekly_history",
        ),
        CheckConstraint(
            "is_suspended IN (0, 1) AND is_virtual IN (0, 1)", name="ck_creator_weekly_flags"
        ),
        Index("ix_creator_weekly_author", author_id, week_start),
        Index(
            "ix_creator_weekly_consistency",
            week_start,
            active_week_count_8w.desc(),
            engagement_up_streak_weeks.desc(),
            author_id,
        ),
        Index(
            "ix_creator_weekly_engagement", week_start, engagement_change_ratio.desc(), author_id
        ),
        Index("ix_creator_weekly_follower_net", week_start, follower_net.desc(), author_id),
        ADMIN,
    )


class CreatorReview(Base):
    __tablename__ = "creator_reviews"
    __table_args__ = (
        monday_check("reviews"),
        UniqueConstraint("idempotency_key", name="uq_creator_reviews_idempotency"),
        Index("ix_creator_reviews_week_author", "week_start", "author_id", "id"),
        Index("ix_creator_reviews_week", "week_start", "id"),
        Index("ix_creator_reviews_author", "author_id", "id"),
        Index("ix_creator_reviews_created", "created_at", "id"),
        CheckConstraint(
            "author_id > 0 AND reviewer_id > 0 AND publication_id > 0 "
            "AND (expected_review_id IS NULL OR expected_review_id > 0)",
            name="ck_creator_reviews_ids",
        ),
        CheckConstraint("decision IN ('approved', 'held')", name="ck_creator_reviews_decision"),
        CheckConstraint(
            "decision <> 'held' OR (note IS NOT NULL AND CHAR_LENGTH(TRIM(note)) > 0)",
            name="ck_creator_reviews_note",
        ).ddl_if(dialect=MYSQL),
        CheckConstraint(
            "idempotency_key REGEXP '^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-"
            "[89ab][0-9a-f]{3}-[0-9a-f]{12}$'",
            name="ck_creator_reviews_key",
        ).ddl_if(dialect=MYSQL),
        ADMIN,
    )

    id: Mapped[int] = mapped_column(BigId, primary_key=True)
    author_id: Mapped[int] = mapped_column(BigId)
    reviewer_id: Mapped[int] = mapped_column(BigId)
    week_start: Mapped[date]
    decision: Mapped[str] = mapped_column(ascii_string(8, binary=True))
    note: Mapped[str | None] = mapped_column(String(500))
    idempotency_key: Mapped[str] = mapped_column(ascii_string(36, binary=True))
    expected_review_id: Mapped[int | None] = mapped_column(BigId)
    publication_id: Mapped[int] = mapped_column(BigId)
    metric_version: Mapped[str] = mapped_column(ascii_string(32))
    metric_computed_at: Mapped[datetime] = mapped_column(UtcDateTime)
    metric_snapshot: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(
        UtcDateTime, server_default=text("CURRENT_TIMESTAMP")
    )
