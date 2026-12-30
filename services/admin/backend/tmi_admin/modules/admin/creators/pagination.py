"""게시 판본에 묶인 작성자 커서와 독립적인 심사 이력 커서."""

import base64
import binascii
import json
import re
from time import time

from tmi_admin.core.errors import AppError
from tmi_admin.core.pagination import invalid_cursor
from tmi_admin.modules.admin.creators.schemas import id_value

MAX_AGE = 15 * 60
CURSOR_PATTERN = re.compile(r"[A-Za-z0-9_-]{1,1024}")


def encode(scope: list, anchor: int, keys: list, publication: int | None = None) -> str:
    data = [
        scope,
        int(time()),
        str(anchor),
        keys,
        None if publication is None else str(publication),
    ]
    return (
        base64.urlsafe_b64encode(json.dumps(data, separators=(",", ":")).encode())
        .decode()
        .rstrip("=")
    )


def decode(cursor: str, scope: list, publication: int | None = None) -> tuple[int, list]:
    if not CURSOR_PATTERN.fullmatch(cursor):
        raise invalid_cursor()
    try:
        decoded = base64.b64decode(cursor + "=" * (-len(cursor) % 4), altchars=b"-_", validate=True)
        found_scope, issued, anchor, keys, found_publication = json.loads(decoded)
        if (
            json.dumps(found_scope, separators=(",", ":"))
            != json.dumps(scope, separators=(",", ":"))
            or type(issued) is not int
            or not isinstance(anchor, str)
            or not isinstance(keys, list)
            or (found_publication is not None and not isinstance(found_publication, str))
        ):
            raise ValueError
        row_id = id_value(anchor)
        publication_id = id_value(found_publication)
    except (binascii.Error, ValueError, TypeError, RecursionError) as error:
        raise invalid_cursor() from error
    if type(row_id) is not int or not 0 < issued <= int(time()):
        raise invalid_cursor()
    if int(time()) - issued >= MAX_AGE or publication_id != publication:
        raise AppError(
            409, "CREATOR_CURSOR_STALE", "목록이 갱신되었습니다. 첫 페이지를 다시 조회해 주세요."
        )
    return row_id, keys
