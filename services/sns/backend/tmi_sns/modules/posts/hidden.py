"""관심 없음(REC-F3). 누른 회원의 추천 피드에서만 빠지고 글과 다른 화면은 그대로다."""

from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from tmi_sns.common.event_log import log_event
from tmi_sns.modules.accounts.models import User
from tmi_sns.modules.posts.events import seen
from tmi_sns.modules.posts.models import HiddenPost
from tmi_sns.modules.posts.service import visible_post


def hide(db: Session, post_id: int, user: User, impression_id: UUID | None = None) -> None:
    """여러 번 눌러도 결과와 기록은 한 번이다."""
    visible_post(db, post_id, user)
    user_id = user.id
    if db.get(HiddenPost, (user_id, post_id)) is not None:
        return
    db.add(HiddenPost(user_id=user_id, post_id=post_id))
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        return
    payload = {"user_id": user_id, "post_id": post_id} | seen(impression_id)
    log_event("post.not_interested", "post", post_id, payload, db=db)


def restore(db: Session, post_id: int, user: User) -> None:
    # 그 사이 지워진 글도 되돌릴 수 있어야 하므로 글 상태를 보지 않는다.
    user_id = user.id
    result = db.execute(
        delete(HiddenPost).where(HiddenPost.user_id == user_id, HiddenPost.post_id == post_id)
    )
    if not result.rowcount:
        db.commit()
        return
    payload = {"user_id": user_id, "post_id": post_id}
    log_event("post.interest_restored", "post", post_id, payload, db=db)


def hidden_post_ids(db: Session, viewer_id: int | None) -> set[int]:
    if viewer_id is None:
        return set()
    return set(db.scalars(select(HiddenPost.post_id).where(HiddenPost.user_id == viewer_id)))
