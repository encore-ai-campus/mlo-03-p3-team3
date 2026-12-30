"""해시태그 정규화와 조회 (BE-TAG-01)."""

import unicodedata

from sqlalchemy import select
from sqlalchemy.orm import Session

from tmi_admin.modules.posts.models import Hashtag, PostHashtag

MAX_TAG_LENGTH = 50


def _clean(raw: str) -> str:
    """표시용 이름: NFKC, 앞뒤 공백·맨 앞 # 제거."""
    return unicodedata.normalize("NFKC", raw).strip().lstrip("#").strip()


def normalize_tag(raw: str) -> str | None:
    """저장·검색용 이름: 표시용 이름을 소문자로. 1–50자가 아니면 None."""
    name = _clean(raw).lower()
    if not name or len(name) > MAX_TAG_LENGTH:
        return None
    return name


def tags_by_post(db: Session, post_ids: list[int], *, latest: bool = False) -> dict[int, list[str]]:
    """글 여러 개의 태그를 한 번에 읽는다(N+1 방지).

    latest면 요청을 시작한 뒤 다른 요청이 바꾼 태그까지 읽는다(잠금 읽기).
    """
    if not post_ids:
        return {}
    stmt = (
        select(PostHashtag.post_id, Hashtag.name)
        .join(Hashtag, Hashtag.id == PostHashtag.hashtag_id)
        .where(PostHashtag.post_id.in_(post_ids))
        .order_by(PostHashtag.post_id, PostHashtag.position)
    )
    if latest:
        stmt = stmt.with_for_update(read=True)
    result: dict[int, list[str]] = {}
    for post_id, name in db.execute(stmt):
        result.setdefault(post_id, []).append(name)
    return result
