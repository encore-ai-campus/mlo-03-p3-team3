"""자동완성과 검색어 사전 제안이 공통으로 쓰는 공개 후보용 자료."""

from datetime import timedelta

import pytest
from sqlalchemy import event, text
from sqlalchemy.orm import Session

from tmi_sns.db.base import utcnow
from tmi_sns.modules.search.models import SearchKeyword


@pytest.fixture
def seed(engine, tmp_path):
    @event.listens_for(engine, "connect")
    def attach(connection, _):
        connection.execute("ATTACH ? AS tmi_admin", (str(tmp_path / "analytics.db"),))

    engine.dispose()
    with engine.begin() as db:
        db.execute(
            text("""CREATE TABLE tmi_admin.search_hourly (
                bucket_start DATETIME, keyword_id INTEGER, searches INTEGER,
                unique_searchers INTEGER, PRIMARY KEY (bucket_start, keyword_id))""")
        )

    hour = utcnow().replace(minute=0, second=0, microsecond=0)

    def add(word, *, status="approved", searches=10, people=5, hours=(1,)):
        with Session(engine) as session:
            keyword = SearchKeyword(normalized=word, review_status=status)
            session.add(keyword)
            session.flush()
            for ago in hours:
                session.execute(
                    text("INSERT INTO tmi_admin.search_hourly VALUES (:bucket, :key, :n, :people)"),
                    {
                        "bucket": (hour - timedelta(hours=ago)).isoformat(" ", "microseconds"),
                        "key": keyword.id,
                        "n": searches,
                        "people": people,
                    },
                )
            session.commit()

    return add
