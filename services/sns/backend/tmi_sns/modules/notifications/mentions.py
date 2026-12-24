"""본문의 @아이디로 태그된 사람에게 알린다 (#196).

아이디는 가입 후 바꿀 수 없으므로 태그 관계를 따로 저장하지 않고 본문에서 읽는다.
화면의 frontend/src/components/common/mention.js와 같은 규칙을 쓴다.
"""

import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from tmi_sns.modules.accounts.models import User
from tmi_sns.modules.notifications.models import Notification
from tmi_sns.modules.notifications.service import notify
from tmi_sns.modules.social.service import is_blocked_between

# 글 하나에서 알림을 보낼 사람 수. 본문에 먼저 나온 순서로 고른다.
MENTION_LIMIT = 10
# 이메일(mail@site)과 주소(/@name) 속 @는 태그가 아니다.
_MENTION = re.compile(r"(?<![A-Za-z0-9_.+\-/@])@([A-Za-z0-9_]{3,20})(?![A-Za-z0-9_])")


def find_handles(text: str) -> list[str]:
    """태그된 아이디를 나온 순서대로, 중복 없이."""
    return list(dict.fromkeys(handle.lower() for handle in _MENTION.findall(text)))


def notify_mentions(
    db: Session,
    *,
    actor_id: int,
    text: str,
    previous: str = "",
    post_id: int,
    post_author_id: int | None,
    source: str,
    exclude: int | None = None,
) -> set[int]:
    """새로 태그된 사람에게 알리고, 알림을 받은 회원 id를 돌려준다.

    source는 태그가 적힌 곳(`post:3`, `comment:7`)이다. 수정할 때는 이전 본문을 previous로 넘긴다.
    exclude는 답글을 받는 회원처럼 이미 다른 알림을 보낸 사람이다.
    이전 본문에 있었거나 같은 곳에서 이미 알린 사람에게는 다시 알리지 않는다.
    """
    before = set(find_handles(previous))
    handles = [handle for handle in find_handles(text)[:MENTION_LIMIT] if handle not in before]
    if not handles:
        return set()

    group_key = f"mention:{source}"
    already = select(Notification.recipient_id).where(
        Notification.recipient_id == User.id, Notification.group_key == group_key
    )
    recipients = db.scalars(
        select(User.id).where(
            User.handle.in_(handles), User.status != "withdrawn", ~already.exists()
        )
    ).all()

    notified = set()
    for recipient_id in recipients:
        if recipient_id == exclude:
            continue
        # 글 작성자와 차단 관계면 알림을 눌러도 글을 볼 수 없다.
        if post_author_id is not None and is_blocked_between(db, recipient_id, post_author_id):
            continue
        if notify(
            db,
            recipient_id=recipient_id,
            actor_id=actor_id,
            type_="mention",
            target_type="post",
            target_id=post_id,
            group_key=group_key,
        ):
            notified.add(recipient_id)
    return notified
