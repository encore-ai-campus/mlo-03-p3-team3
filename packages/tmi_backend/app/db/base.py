"""모든 모듈이 같이 쓰는 ORM Base와 공통 컬럼 (BE-CORE-01).

시각은 UTC를 시간대 없이(naive) 저장한다. MariaDB에서는 DATETIME(3)이다.
"""

from datetime import UTC, datetime

from sqlalchemy import BigInteger, DateTime, Integer, SmallInteger
from sqlalchemy.dialects import mysql
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

# MariaDB는 BIGINT UNSIGNED, 테스트용 SQLite는 자동 증가가 되도록 INTEGER로 만든다.
BigId = (
    BigInteger()
    .with_variant(mysql.BIGINT(unsigned=True), "mysql", "mariadb")
    .with_variant(Integer(), "sqlite")
)
TinyInt = SmallInteger().with_variant(mysql.TINYINT(), "mysql", "mariadb")
UtcDateTime = DateTime().with_variant(mysql.DATETIME(fsp=3), "mysql", "mariadb")


def utcnow() -> datetime:
    """DB에 저장하는 현재 시각(UTC, 시간대 정보 없음, 밀리초까지)."""
    now = datetime.now(UTC).replace(tzinfo=None)
    return now.replace(microsecond=now.microsecond // 1000 * 1000)


class Base(DeclarativeBase):
    pass


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow, onupdate=utcnow)
