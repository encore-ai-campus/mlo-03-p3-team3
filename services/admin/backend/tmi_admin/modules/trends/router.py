from datetime import date
from typing import Annotated

from fastapi import APIRouter, Query

from tmi_admin.common.deps import Db
from tmi_admin.modules.admin.access import Analyst, Operator, Staff
from tmi_admin.modules.trends import service
from tmi_admin.modules.trends.schemas import TopicReview

router = APIRouter(prefix="/api/admin/trends", tags=["trends"])
Limit = Annotated[int, Query(ge=1, le=100)]


@router.get("/gaps")
def gaps(user: Analyst, db: Db, day: date | None = None, limit: Limit = 50) -> dict:
    return service.list_topics(db, day, limit, metrics=True)


@router.get("/topics")
def topics(user: Staff, db: Db, day: date | None = None, limit: Limit = 50) -> dict:
    return service.list_topics(db, day, limit, metrics=False)


@router.patch("/topics/{topic_id}")
def review_topic(topic_id: int, payload: TopicReview, user: Operator, db: Db) -> dict:
    return service.review(db, user, topic_id, payload)
