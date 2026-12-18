from collections.abc import Iterator

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.errors import service_unavailable

engine = create_engine(settings.database_url, pool_pre_ping=True) if settings.database_url else None


def get_db() -> Iterator[Session]:
    """요청 하나에 세션 하나. 서비스 함수가 commit하고, 커밋하지 않은 변경은 닫을 때 되돌린다."""
    if engine is None:
        raise service_unavailable()

    with Session(engine) as session:
        yield session
