"""알림 (BE-NOTI-01–03).

다른 모듈은 notify()만 부르고 커밋은 부른 쪽 트랜잭션에 맡긴다.
"""

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from tmi_sns.core.pagination import older_than, split_page
from tmi_sns.db.base import utcnow
from tmi_sns.modules.accounts.models import User
from tmi_sns.modules.notifications.models import Notification, NotificationSetting
from tmi_sns.modules.notifications.schemas import (
    MarkRead,
    NotificationItem,
    NotificationPage,
    NotificationSettings,
)
from tmi_sns.modules.social.service import blocked_user_ids, is_blocked_between, summary

# 회원이 끌 수 있는 종류. moderation(운영 조치) 알림은 끌 수 없다.
SETTABLE_TYPES = ("comment", "mention", "like", "follow", "invite")
# 따로 끄고 켜지 않고 다른 종류의 설정을 따르는 알림
_SETTING_OF = {"reply": "comment", "repost": "like"}


def _enabled(db: Session, user_id: int, type_: str) -> bool:
    type_ = _SETTING_OF.get(type_, type_)
    if type_ not in SETTABLE_TYPES:
        return True
    setting = db.get(NotificationSetting, (user_id, type_))
    return setting is None or setting.enabled


def notify(
    db: Session,
    *,
    recipient_id: int | None,
    actor_id: int | None,
    type_: str,
    target_type: str,
    target_id: int,
    group_key: str,
) -> bool:
    """알림을 만들거나 같은 묶음에 더하면 True. 자기 행동·꺼 둔 종류·차단 관계는 건너뛴다."""
    if recipient_id is None or recipient_id == actor_id:
        return False
    if not _enabled(db, recipient_id, type_):
        return False
    if actor_id is not None and is_blocked_between(db, recipient_id, actor_id):
        return False

    now = utcnow()
    existing = db.scalar(
        select(Notification).where(
            Notification.recipient_id == recipient_id, Notification.group_key == group_key
        )
    )
    if existing is not None:
        # 이미 읽은 묶음이면 새로 센다.
        existing.group_count = 1 if existing.read_at is not None else existing.group_count + 1
        existing.actor_id = actor_id
        existing.read_at = None
        existing.created_at = now
        return True

    notification = Notification(
        recipient_id=recipient_id,
        actor_id=actor_id,
        type=type_,
        target_type=target_type,
        target_id=target_id,
        group_key=group_key,
        created_at=now,
    )
    try:
        with db.begin_nested():
            db.add(notification)
    except IntegrityError:
        # 같은 묶음이 동시에 만들어진 경우. 숫자만 올린다.
        db.execute(
            update(Notification)
            .where(Notification.recipient_id == recipient_id, Notification.group_key == group_key)
            .values(group_count=Notification.group_count + 1, actor_id=actor_id, read_at=None)
        )
    return True


def unread_count(db: Session, user: User) -> int:
    stmt = select(func.count()).where(
        Notification.recipient_id == user.id, Notification.read_at.is_(None)
    )
    hidden = blocked_user_ids(db, user.id)
    if hidden:
        stmt = stmt.where(
            (Notification.actor_id.is_(None)) | (Notification.actor_id.notin_(hidden))
        )
    return db.scalar(stmt) or 0


def list_notifications(db: Session, user: User, limit: int, cursor: str | None) -> NotificationPage:
    stmt = select(Notification).where(Notification.recipient_id == user.id)
    hidden = blocked_user_ids(db, user.id)
    if hidden:
        stmt = stmt.where(
            (Notification.actor_id.is_(None)) | (Notification.actor_id.notin_(hidden))
        )
    condition = older_than(Notification.created_at, Notification.id, cursor)
    if condition is not None:
        stmt = stmt.where(condition)
    rows = list(
        db.scalars(
            stmt.order_by(Notification.created_at.desc(), Notification.id.desc()).limit(limit + 1)
        )
    )
    page, next_cursor = split_page(rows, limit, key=lambda row: (row.created_at, row.id))
    items = [
        NotificationItem(
            id=row.id,
            type=row.type,
            actor=summary(row.actor)
            if row.actor is not None and row.actor.status != "withdrawn"
            else None,
            target_type=row.target_type,
            target_id=row.target_id,
            group_count=row.group_count,
            read=row.read_at is not None,
            created_at=row.created_at,
        )
        for row in page
    ]
    return NotificationPage(
        items=items, next_cursor=next_cursor, unread_count=unread_count(db, user)
    )


def mark_read(db: Session, user: User, payload: MarkRead) -> None:
    stmt = update(Notification).where(
        Notification.recipient_id == user.id, Notification.read_at.is_(None)
    )
    if not payload.all:
        stmt = stmt.where(Notification.id.in_(payload.ids))
    db.execute(stmt.values(read_at=utcnow()))
    db.commit()


def get_settings(db: Session, user: User) -> NotificationSettings:
    stored = {
        row.type: row.enabled
        for row in db.scalars(
            select(NotificationSetting).where(NotificationSetting.user_id == user.id)
        )
    }
    return NotificationSettings(**{name: stored.get(name, True) for name in SETTABLE_TYPES})


def update_settings(db: Session, user: User, payload: NotificationSettings) -> NotificationSettings:
    for name, enabled in payload.model_dump(exclude_none=True).items():
        setting = db.get(NotificationSetting, (user.id, name))
        if setting is None:
            db.add(NotificationSetting(user_id=user.id, type=name, enabled=enabled))
        else:
            setting.enabled = enabled
    db.commit()
    return get_settings(db, user)
