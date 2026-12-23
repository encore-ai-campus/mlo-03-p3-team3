"""해시태그 추출·정규화·저장 (BE-TAG-01)."""

import re
import unicodedata

from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.modules.posts.models import Hashtag, PostHashtag

MAX_TAGS = 5
MAX_TAG_LENGTH = 50
_HASHTAG_IN_TEXT = re.compile(r"#(\w+)")


def _clean(raw: str) -> str:
    """표시용 이름: NFKC, 앞뒤 공백·맨 앞 # 제거."""
    return unicodedata.normalize("NFKC", raw).strip().lstrip("#").strip()


def normalize_tag(raw: str) -> str | None:
    """저장·검색용 이름: 표시용 이름을 소문자로. 1–50자가 아니면 None."""
    name = _clean(raw).lower()
    if not name or len(name) > MAX_TAG_LENGTH:
        return None
    return name


def collect_tags(content: str, tags: list[str]) -> list[tuple[str, str]]:
    """tags 필드 먼저, 그다음 본문의 #태그 순서로 합쳐 (name, display_name)을 최대 5개 돌려준다."""
    found: dict[str, str] = {}
    for raw in [*tags, *_HASHTAG_IN_TEXT.findall(unicodedata.normalize("NFKC", content))]:
        name = normalize_tag(raw)
        if name and name not in found:
            found[name] = _clean(raw)
        if len(found) == MAX_TAGS:
            break
    return list(found.items())


def _get_or_create(db: Session, name: str, display_name: str) -> Hashtag:
    tag = db.scalar(select(Hashtag).where(Hashtag.name == name))
    if tag is not None:
        return tag
    try:
        # 다른 요청이 같은 태그를 먼저 만들었으면 이 부분만 되돌리고 다시 읽는다.
        with db.begin_nested():
            tag = Hashtag(name=name, display_name=display_name)
            db.add(tag)
        return tag
    except IntegrityError:
        return db.scalars(select(Hashtag).where(Hashtag.name == name)).one()


def replace_post_tags(db: Session, post_id: int, tags: list[tuple[str, str]]) -> list[str]:
    """글의 태그를 통째로 다시 계산한다. 새 태그는 review_status=pending으로 만든다."""
    db.execute(delete(PostHashtag).where(PostHashtag.post_id == post_id))
    for position, (name, display_name) in enumerate(tags):
        tag = _get_or_create(db, name, display_name)
        db.add(PostHashtag(post_id=post_id, hashtag_id=tag.id, position=position))
    return [name for name, _ in tags]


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
