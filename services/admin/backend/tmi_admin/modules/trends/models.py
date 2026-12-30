from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import JSON, Numeric, String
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
