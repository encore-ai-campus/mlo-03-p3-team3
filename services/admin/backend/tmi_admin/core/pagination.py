"""커서 페이지 (BE-CORE-04, API 명세 §1.3). 정렬은 (created_at DESC, id DESC)."""

import base64
import binascii
import json
from datetime import datetime
from typing import Annotated

from fastapi import Query
from sqlalchemy import ColumnElement, and_, func, or_

from tmi_admin.core.errors import AppError

DEFAULT_LIMIT = 20
MAX_LIMIT = 50

Limit = Annotated[int, Query(ge=1, le=MAX_LIMIT)]
# 쪽 번호로 읽는 목록. 보내지 않으면 커서로 이어 읽는다.
PageNumber = Annotated[int | None, Query(alias="page", ge=1, le=100_000)]


def invalid_cursor() -> AppError:
    return AppError(422, "INVALID_CURSOR", "목록 위치 값이 올바르지 않습니다.")


def encode_cursor(created_at: datetime, row_id: int) -> str:
    raw = json.dumps({"c": created_at.isoformat(), "i": row_id}, separators=(",", ":"))
    return base64.urlsafe_b64encode(raw.encode()).decode().rstrip("=")


def decode_cursor(cursor: str) -> tuple[datetime, int]:
    try:
        padded = cursor + "=" * (-len(cursor) % 4)
        data = json.loads(base64.urlsafe_b64decode(padded.encode()))
        created_at = datetime.fromisoformat(data["c"])
        row_id = data["i"]
    except (binascii.Error, ValueError, KeyError, TypeError) as error:
        raise invalid_cursor() from error
    if not isinstance(row_id, int) or isinstance(row_id, bool) or created_at.tzinfo is not None:
        raise invalid_cursor()
    return created_at, row_id


# 섞거나 점수로 정렬한 목록은 (created_at, id)로 이어 갈 수 없어 남은 순서를 커서에 담는다.
MAX_CURSOR_IDS = 200


def encode_ids(ids: list[int]) -> str | None:
    if not ids:
        return None
    raw = json.dumps({"ids": ids}, separators=(",", ":"))
    return base64.urlsafe_b64encode(raw.encode()).decode().rstrip("=")


def decode_ids(cursor: str) -> list[int]:
    """클라이언트가 바꿀 수 있는 값이다. 글을 읽을 때 공개·차단 조건을 다시 확인해야 한다."""
    try:
        padded = cursor + "=" * (-len(cursor) % 4)
        ids = json.loads(base64.urlsafe_b64decode(padded.encode()))["ids"]
    except (binascii.Error, ValueError, KeyError, TypeError) as error:
        raise invalid_cursor() from error
    if (
        not isinstance(ids, list)
        or not 0 < len(ids) <= MAX_CURSOR_IDS
        or any(type(i) is not int or not 0 < i < 2**63 for i in ids)
    ):
        raise invalid_cursor()
    return ids


def older_than(created_col, id_col, cursor: str | None) -> ColumnElement[bool] | None:
    """커서 위치보다 뒤(더 오래된) 행만 남기는 조건. 같은 시각이면 id로 가른다."""
    if cursor is None:
        return None
    created_at, row_id = decode_cursor(cursor)
    return or_(created_col < created_at, and_(created_col == created_at, id_col < row_id))


def newer_than(created_col, id_col, cursor: str | None) -> ColumnElement[bool] | None:
    """오래된 순 목록(댓글)용. 커서 위치보다 뒤(더 새로운) 행만 남긴다."""
    if cursor is None:
        return None
    created_at, row_id = decode_cursor(cursor)
    return or_(created_col > created_at, and_(created_col == created_at, id_col > row_id))


def split_page(rows: list, limit: int, key) -> tuple[list, str | None]:
    """limit + 1건을 조회한 결과를 자르고 다음 커서를 만든다. key(row) -> (created_at, id)."""
    if len(rows) <= limit:
        return rows, None
    page = rows[:limit]
    return page, encode_cursor(*key(page[-1]))


def read_page(db, stmt, created_col, id_col, limit: int, cursor: str | None, number: int | None):
    """최신 순 한 쪽의 행과 함께 내려줄 위치 정보. 쪽 번호가 있으면 전체 개수도 센다."""
    ordered = stmt.order_by(created_col.desc(), id_col.desc()).limit(limit + 1)
    extra = {}
    if number is not None:
        ordered = ordered.offset((number - 1) * limit)
        extra["total"] = db.scalar(
            stmt.with_only_columns(func.count(id_col), maintain_column_froms=True)
        )
    elif (condition := older_than(created_col, id_col, cursor)) is not None:
        ordered = ordered.where(condition)
    rows = db.execute(ordered).all()
    items, token = split_page(
        rows, limit, lambda row: (getattr(row[0], created_col.key), row[0].id)
    )
    return items, {"next_cursor": token, **extra}
