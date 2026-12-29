from fastapi import APIRouter, Response, status

from tmi_sns.common.deps import CurrentUser, Db
from tmi_sns.core.pagination import DEFAULT_LIMIT, Limit
from tmi_sns.modules.notifications import service
from tmi_sns.modules.notifications.schemas import MarkRead, NotificationPage, NotificationSettings

router = APIRouter(prefix="/api/me", tags=["notifications"])


@router.get("/notifications", response_model=NotificationPage)
def list_notifications(
    user: CurrentUser, db: Db, limit: Limit = DEFAULT_LIMIT, cursor: str | None = None
) -> NotificationPage:
    return service.list_notifications(db, user, limit, cursor)


@router.post("/notifications/read", status_code=status.HTTP_204_NO_CONTENT, response_class=Response)
def mark_read(payload: MarkRead, user: CurrentUser, db: Db) -> None:
    service.mark_read(db, user, payload)


@router.get("/notification-settings", response_model=NotificationSettings)
def read_settings(user: CurrentUser, db: Db) -> NotificationSettings:
    return service.get_settings(db, user)


@router.put("/notification-settings", response_model=NotificationSettings)
def write_settings(payload: NotificationSettings, user: CurrentUser, db: Db):
    return service.update_settings(db, user, payload)
