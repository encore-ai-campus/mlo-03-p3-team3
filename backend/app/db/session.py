from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.core.config import DATABASE_URL

engine = create_engine(DATABASE_URL, pool_pre_ping=True) if DATABASE_URL else None


def get_db():
    if engine is None:
        yield None
        return

    with Session(engine) as session:
        yield session
