from datetime import datetime

from sqlalchemy import BigInteger, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, BigId, UtcDateTime, utcnow


class SearchKeyword(Base):
    """검색어 사전 (ERD §5, 마이그레이션 009).

    회원과 연결하지 않고, 원문 검색어도 저장하지 않는다.
    """

    __tablename__ = "search_keywords"

    id: Mapped[int] = mapped_column(BigId, primary_key=True)
    normalized: Mapped[str] = mapped_column(String(50), unique=True)
    review_status: Mapped[str] = mapped_column(String(20), default="pending")
    reviewed_by: Mapped[int | None] = mapped_column(BigInteger, default=None)
    reviewed_at: Mapped[datetime | None] = mapped_column(UtcDateTime, default=None)
    first_seen_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)
