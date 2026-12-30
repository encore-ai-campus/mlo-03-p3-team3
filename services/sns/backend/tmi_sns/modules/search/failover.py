"""게시물 검색에서 ES 반복 장애를 차단하고 한도가 있는 대체 조회만 허용한다."""

import logging
from collections import Counter
from threading import Lock
from time import monotonic
from weakref import WeakKeyDictionary

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from tmi_sns.core.config import settings
from tmi_sns.core.errors import service_unavailable
from tmi_sns.modules.posts.models import Post

logger = logging.getLogger(__name__)
PAUSE = 10
MAX_ROWS = 500
_counts = Counter()
_lock = Lock()
_circuits = WeakKeyDictionary()


def note(event):
    # 로그 폭주를 피하고 검색어나 예외 원문을 남기지 않는다.
    with _lock:
        _counts[event] += 1
        count = _counts[event]
    if count == 1 or count % 100 == 0 or event in ("open", "recovered"):
        logger.warning("search_es event=%s count=%d", event, count)


class Unavailable(Exception):
    """분류된 실패 사유만 보관한다."""


class Circuit:
    def __init__(self):
        self.lock = Lock()
        self.generation = 0
        self.failures = 0
        self.retry_at = 0
        self.probing = False

    def enter(self):
        with self.lock:
            if self.probing or monotonic() < self.retry_at:
                return None
            self.probing = bool(self.retry_at)
            return self.generation

    def finish(self, token, error):
        with self.lock:
            if token != self.generation:
                return  # 차단 전에 시작한 응답이 복구 판정을 덮지 않는다.
            if error is None:
                if self.probing:
                    note("recovered")
                self.failures = self.retry_at = 0
            else:
                self.failures += 1
                if self.failures >= 3:
                    self.generation += 1
                    self.retry_at = monotonic() + PAUSE
                    note("open")
            self.probing = False


def circuit(client):
    with _lock:
        if client not in _circuits:
            _circuits[client] = Circuit()
        return _circuits[client]


class Budget:
    """프로세스당 한 번에 한 요청, 시작 시각 기준 초당 한 건. 대기열은 두지 않는다."""

    def __init__(self):
        self.lock = Lock()
        self.next_at = 0

    def __enter__(self):
        if not self.lock.acquire(blocking=False):
            note("busy")
            raise service_unavailable()
        now = monotonic()
        if now < self.next_at:
            self.lock.release()
            note("throttled")
            raise service_unavailable()
        self.next_at = now + 1

    def __exit__(self, *args):
        self.lock.release()


budget = Budget()


def _limited(db, stmt):
    conn = db.connection()
    if not getattr(conn.dialect, "is_mariadb", False):
        raise service_unavailable()
    # MariaDB의 문장별 제한은 풀에 반환되는 연결의 세션 설정을 변경하지 않는다.
    sql = stmt.compile(dialect=conn.dialect, compile_kwargs={"render_postcompile": True})
    params = sql.params
    if sql.positiontup:
        params = tuple(params[key] for key in sql.positiontup)
    return conn.exec_driver_sql(
        "SET STATEMENT max_statement_time=0.1 FOR " + str(sql), params
    ).all()


def fallback(db, stmt, size, cursor):
    if not settings.search_db_fallback_enabled or cursor is not None:
        raise service_unavailable()
    with budget:
        order = (Post.created_at.desc(), Post.id.desc())
        try:
            ids = _limited(
                db,
                select(Post.id).where(Post.status == "active").order_by(*order).limit(MAX_ROWS + 1),
            )
            if not ids:
                rows = []
            else:
                # 재검사용 원래 조건에만 범위를 덧붙인다. ES에서 받은 일부 후보는 사용하지 않는다.
                rows = _limited(
                    db,
                    stmt.where(Post.id.in_([row.id for row in ids[:MAX_ROWS]]))
                    .with_hint(Post.__table__, "FORCE INDEX (PRIMARY)", dialect_name="*")
                    .order_by(*order)
                    .limit(size),
                )
        except SQLAlchemyError:
            note("fallback_error")
            raise service_unavailable() from None
        if len(ids) > MAX_ROWS and len(rows) < size:
            note("incomplete")
            raise service_unavailable()
        note("fallback_success")
        return rows
