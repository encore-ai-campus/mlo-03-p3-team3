"""홈 피드 (BE-FEED-01–03). 게시물 조회 출발점(public_posts)과 페이지 함수를 그대로 쓴다."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from tmi_sns.core.errors import auth_required
from tmi_sns.modules.accounts.models import User
from tmi_sns.modules.posts.models import Post
from tmi_sns.modules.posts.schemas import PostPage
from tmi_sns.modules.posts.service import count_newer, page_of, public_posts
from tmi_sns.modules.social.models import Follow
from tmi_sns.modules.social.service import blocked_user_ids


def _following_authors(db: Session, user: User) -> list[int]:
    """내가 팔로우한 사람 + 나."""
    followees = db.scalars(select(Follow.followee_id).where(Follow.follower_id == user.id))
    return [user.id, *followees]


def feed(db: Session, tab: str, viewer: User | None, limit: int, cursor: str | None) -> PostPage:
    hidden = blocked_user_ids(db, viewer.id if viewer else None)
    stmt = public_posts(viewer, hidden)
    if tab == "following":
        if viewer is None:
            raise auth_required()
        stmt = stmt.where(Post.author_id.in_(_following_authors(db, viewer)))
    return page_of(db, stmt, viewer, limit, cursor)


def new_count(db: Session, tab: str, viewer: User | None, since_id: int) -> int:
    if tab == "following":
        if viewer is None:
            raise auth_required()
        return count_newer(db, viewer, since_id, _following_authors(db, viewer))
    return count_newer(db, viewer, since_id)
