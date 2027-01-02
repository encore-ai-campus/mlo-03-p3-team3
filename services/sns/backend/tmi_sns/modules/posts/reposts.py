"""리포스트 (#729). 남의 글을 내 팔로워에게 다시 보여 준다. 피드에는 feed/recommend.py가 섞는다."""

from uuid import UUID

from sqlalchemy import delete
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from tmi_sns.modules.accounts.models import User
from tmi_sns.modules.notifications.service import notify
from tmi_sns.modules.posts.events import record_repost
from tmi_sns.modules.posts.models import Repost
from tmi_sns.modules.posts.service import invalid_state, lock_post


def add(db: Session, post_id: int, user: User, impression_id: UUID | None = None) -> None:
    post = lock_post(db, post_id, user)  # 좋아요와 같다. 묶은 알림의 수가 동시에 눌러도 맞는다.
    if post.author_id == user.id:
        raise invalid_state("내 글은 리포스트할 수 없습니다.")
    if post.status == "ad":
        # 광고가 노출 집계와 횟수 제한을 거치지 않고 퍼지는 것을 막는다.
        raise invalid_state("광고는 리포스트할 수 없습니다.")
    if db.get(Repost, (user.id, post.id)) is not None:
        return
    db.add(Repost(user_id=user.id, post_id=post.id))
    try:
        db.flush()  # 리포스트 행을 먼저 잠가야 이벤트 순서가 실제로 누른 순서와 같다.
        record_repost(db, "repost.added", user.id, post.id, impression_id)
        notify(
            db,
            recipient_id=post.author_id,
            actor_id=user.id,
            type_="repost",
            target_type="post",
            target_id=post.id,
            group_key=f"repost:post:{post.id}",
        )
        db.commit()
    except IntegrityError:
        db.rollback()


def remove(db: Session, post_id: int, user: User) -> None:
    # 원본이 지워졌거나 차단 관계가 됐어도 취소할 수 있어야 하므로 글 상태를 보지 않는다.
    result = db.execute(delete(Repost).where(Repost.user_id == user.id, Repost.post_id == post_id))
    if result.rowcount:
        record_repost(db, "repost.removed", user.id, post_id)
    db.commit()
