"""바뀐 게시물을 Elasticsearch에 이어서 반영한다 (#144).

  python data-pipelines/ingestion/elasticsearch/sync.py --state /var/lib/tmi-search-sync/state.json

- event_outbox를 몇 초마다 읽어 바뀐 글의 번호를 알아내고, 내용은 posts에서 다시 읽는다.
  공개 글이면 덮어쓰고 아니면 지운다. 같은 이벤트를 두 번 처리하거나 순서가 바뀌어도 결과가 같다.
- 처음 시작할 때와 하루에 한 번 전체를 대조해 빠졌거나 남은 문서를 바로잡는다.
- MariaDB에는 쓰지 않는다. 읽은 위치는 --state 파일에 둔다.
- 여러 곳에서 켜도 하나만 동작한다(MariaDB 이름 잠금).
- Kafka를 쓰게 되면 read_changes()만 토픽을 읽도록 바꾼다.
"""

import argparse
import json
import logging
import os
import sys
import time
from collections.abc import Iterable
from dataclasses import asdict, dataclass
from datetime import timedelta
from pathlib import Path

import backfill  # 같은 폴더. SNS 백엔드 경로를 여기서 등록한다.
import httpx2
from sqlalchemy import and_, func, select, text
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from tmi_sns.core.config import settings
from tmi_sns.db import elasticsearch
from tmi_sns.db.base import utcnow
from tmi_sns.db.session import engine
from tmi_sns.modules.events.models import EventOutbox
from tmi_sns.modules.moderation.models import Action
from tmi_sns.modules.posts.models import Post

logger = logging.getLogger("search-sync")

POST_EVENTS = ("post.created", "post.updated", "post.deleted")
MODERATION_EVENT = "moderation.action_applied"
BATCH = 500
# 번호가 앞선 이벤트가 늦게 커밋될 수 있다. 이 시간이 지난 이벤트까지만 '읽음'으로 넘긴다.
SETTLE = timedelta(minutes=5)
LOCK_NAME = "tmi-search-sync"
MAX_WAIT = 60


@dataclass
class State:
    """last_event_id까지는 모두 반영했다. reconciled_at은 마지막 전체 대조 시각(유닉스 초)."""

    last_event_id: int = 0
    reconciled_at: float = 0

    @classmethod
    def load(cls, path: Path) -> "State | None":
        return cls(**json.loads(path.read_text(encoding="utf-8"))) if path.exists() else None

    def save(self, path: Path) -> None:
        # 쓰다가 멈춰도 이전 파일이 남도록 바꿔치기한다.
        temporary = path.with_suffix(".tmp")
        temporary.write_text(json.dumps(asdict(self)), encoding="utf-8")
        os.replace(temporary, path)


def read_changes(db: Session, after_id: int, seen: set[int]) -> tuple[dict[int, int], int]:
    """아직 처리하지 않은 {이벤트 번호: 글 번호}와, 다음부터 읽기 시작할 위치."""
    settled_before = utcnow() - SETTLE
    changes: dict[int, int] = {}
    position, settled = after_id, after_id
    while True:
        rows = db.execute(
            select(
                EventOutbox.id,
                EventOutbox.event_type,
                EventOutbox.aggregate_id,
                EventOutbox.occurred_at,
                Action.target_type,
                Action.target_id,
            )
            .outerjoin(
                Action,
                and_(
                    EventOutbox.event_type == MODERATION_EVENT,
                    Action.id == EventOutbox.aggregate_id,
                ),
            )
            .where(
                EventOutbox.id > position,
                EventOutbox.event_type.in_((*POST_EVENTS, MODERATION_EVENT)),
            )
            .order_by(EventOutbox.id)
            .limit(BATCH)
        ).all()
        for row in rows:
            position = row.id
            if settled_before is not None and row.occurred_at <= settled_before:
                settled = row.id
            else:
                settled_before = None  # 여기부터는 다음에도 다시 읽는다.
            if row.id in seen:
                continue
            if row.event_type in POST_EVENTS:
                changes[row.id] = row.aggregate_id
            elif row.target_type == "post":
                changes[row.id] = row.target_id
        if len(rows) < BATCH:
            return changes, settled


def send(client: httpx2.Client, upserts: Iterable[dict], deletes: Iterable[int]) -> int:
    """색인·삭제를 한 번에 보낸다. 끝내 거부된 문서는 기록하고 건너뛰어 전체를 막지 않는다."""
    pending: dict[str, dict | None] = {str(doc["post_id"]): doc for doc in upserts}
    pending |= {str(post_id): None for post_id in deletes}
    rejected = 0
    for attempt in range(3):
        if not pending:
            break
        if attempt:
            time.sleep(2 ** (attempt - 1))
        lines = []
        for key, doc in pending.items():
            lines.append(json.dumps({"index" if doc else "delete": {"_id": key}}))
            if doc:
                lines.append(json.dumps(doc, ensure_ascii=False))
        response = client.post(
            "_bulk",
            content=("\n".join(lines) + "\n").encode(),
            headers={"Content-Type": "application/x-ndjson"},
        )
        if response.status_code in backfill.RETRYABLE and attempt < 2:
            continue
        retry = {}
        items = response.raise_for_status().json()["items"]
        for (key, doc), item in zip(pending.items(), items, strict=True):
            action, result = next(iter(item.items()))
            status = result["status"]
            if result["_id"] != key:
                raise RuntimeError("Bulk 응답의 문서 ID가 일치하지 않습니다.")
            if status in backfill.RETRYABLE:
                retry[key] = doc
            elif status not in (200, 201) and not (action == "delete" and status == 404):
                rejected += 1
                logger.error("게시물 %s 반영 거부 (HTTP %s)", key, status)
        pending = retry
    if pending:
        raise RuntimeError(f"게시물 {len(pending)}건을 반영하지 못했습니다.")
    return rejected


def apply(client: httpx2.Client, db_engine: Engine, post_ids: Iterable[int]) -> tuple[int, int]:
    """글의 지금 상태를 ES에 맞춘다. (색인한 수, 지운 수)"""
    ids = sorted(set(post_ids))
    indexed = 0
    for start in range(0, len(ids), BATCH):
        part = ids[start : start + BATCH]
        with Session(db_engine) as db:
            docs = backfill.documents(db, Post.id.in_(part))
        send(client, docs, set(part) - {doc["post_id"] for doc in docs})
        indexed += len(docs)
    return indexed, len(ids) - indexed


def reconcile(client: httpx2.Client, db_engine: Engine) -> tuple[int, int]:
    """공개 글을 모두 다시 넣고, 공개가 아닌데 남은 문서를 지운다. (색인한 수, 지운 수)"""
    with Session(db_engine) as db:
        until_id = db.scalar(select(func.max(Post.id))) or 0
    indexed = after_id = 0
    while True:
        with Session(db_engine) as db:
            docs = backfill.read_batch(db, after_id, until_id, BATCH)
        if not docs:
            break
        send(client, docs, ())
        indexed, after_id = indexed + len(docs), docs[-1]["post_id"]

    deleted, body = 0, {"size": 1000, "_source": False, "sort": [{"post_id": "asc"}]}
    while True:
        data = client.post("_search", json=body).raise_for_status().json()
        # 일부만 조회된 결과로 판단하지 않는다.
        if data["timed_out"] or data["_shards"]["failed"]:
            raise RuntimeError("색인 전체를 조회하지 못했습니다.")
        hits = data["hits"]["hits"]
        if not hits:
            return indexed, deleted
        ids = {int(hit["_id"]) for hit in hits}
        with Session(db_engine) as db:
            public = set(
                db.scalars(select(Post.id).where(Post.id.in_(ids), Post.status == "active"))
            )
        extra = ids - public
        if extra:
            send(client, (), extra)
            deleted += len(extra)
        body["search_after"] = hits[-1]["sort"]


class Syncer:
    def __init__(self, client: httpx2.Client, db_engine: Engine, path: Path, every: float):
        self.client, self.engine, self.path, self.every = client, db_engine, path, every
        self.state = State.load(path)
        self.seen: set[int] = set()

    def step(self) -> None:
        """한 번 확인하고 반영한다. 실패하면 위치를 옮기지 않으므로 다음에 같은 곳부터 다시 한다."""
        if self.state is None:
            # 전체 대조를 시작하기 전의 위치를 기억해야 대조하는 동안 바뀐 글을 놓치지 않는다.
            with Session(self.engine) as db:
                last = db.scalar(
                    select(func.max(EventOutbox.id)).where(
                        EventOutbox.occurred_at <= utcnow() - SETTLE
                    )
                )
            self.state = State(last_event_id=last or 0)
        if time.time() - self.state.reconciled_at >= self.every:
            started = time.time()
            logger.info("전체 대조 시작")
            indexed, deleted = reconcile(self.client, self.engine)
            self.state.reconciled_at = started
            self.state.save(self.path)
            logger.info(
                "전체 대조 끝: 색인 %s건, 삭제 %s건, %.0f초",
                indexed,
                deleted,
                time.time() - started,
            )

        with Session(self.engine) as db:
            changes, settled = read_changes(db, self.state.last_event_id, self.seen)
        if changes:
            indexed, deleted = apply(self.client, self.engine, changes.values())
            logger.info("변경 반영: 색인 %s건, 삭제 %s건", indexed, deleted)
        self.seen = {i for i in self.seen | changes.keys() if i > settled}
        self.state.last_event_id = settled
        # 바뀐 것이 없어도 저장한다. 파일의 수정 시각으로 동작 여부를 확인할 수 있다.
        self.state.save(self.path)


def holds_lock(connection: Connection) -> bool:
    return bool(
        connection.scalar(text("SELECT IS_USED_LOCK(:n) = CONNECTION_ID()"), {"n": LOCK_NAME})
    )


def run(syncer: Syncer, connection: Connection, interval: float, once: bool) -> None:
    failures = 0
    while True:
        if not holds_lock(connection):
            raise RuntimeError("DB 연결이 끊겨 단독 실행을 보장할 수 없습니다. 다시 시작하세요.")
        try:
            syncer.step()
            failures = 0
        except (httpx2.HTTPError, SQLAlchemyError, RuntimeError, ValueError, KeyError) as error:
            if once:
                raise
            failures += 1
            # 예외 메시지에는 글이나 접속 정보가 들어갈 수 있어 종류와 상태 코드만 남긴다.
            code = error.response.status_code if isinstance(error, httpx2.HTTPStatusError) else ""
            logger.error("반영 실패 %s회째: %s %s", failures, type(error).__name__, code)
        if once:
            return
        time.sleep(min(interval * 2**failures, MAX_WAIT) if failures else interval)


def main() -> int:
    parser = argparse.ArgumentParser(description="바뀐 게시물을 Elasticsearch에 이어서 반영한다.")
    parser.add_argument("--state", required=True, type=Path, help="읽은 위치를 저장할 파일")
    parser.add_argument("--index", default=settings.elasticsearch_post_index, help="물리 인덱스")
    parser.add_argument("--interval", type=float, default=3, help="확인 간격(초)")
    parser.add_argument("--reconcile-hours", type=float, default=24, help="전체 대조 간격(시간)")
    parser.add_argument("--once", action="store_true", help="한 번만 반영하고 끝낸다")
    args = parser.parse_args()
    if args.interval < 1 or args.reconcile_hours < 1:
        parser.error("--interval은 1초, --reconcile-hours는 1시간 이상이어야 합니다.")
    if engine is None or not settings.elasticsearch_url:
        parser.error("DATABASE_URL과 ELASTICSEARCH_URL을 설정하세요.")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("httpx2").setLevel(logging.WARNING)
    try:
        # 이름 잠금은 이 연결이 살아 있는 동안만 유지된다. 프로그램이 죽으면 저절로 풀린다.
        with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
            if connection.scalar(text("SELECT GET_LOCK(:n, 0)"), {"n": LOCK_NAME}) != 1:
                logger.error("다른 곳에서 이미 실행 중입니다.")
                return 1
            with elasticsearch.connect(args.index, timeout=30) as client:
                backfill.prepare(client, args.index, create=False)
                syncer = Syncer(client, engine, args.state, args.reconcile_hours * 3600)
                run(syncer, connection, args.interval, args.once)
    except KeyboardInterrupt:
        return 0
    except httpx2.HTTPStatusError as error:
        logger.error("Elasticsearch 요청 실패 (HTTP %s)", error.response.status_code)
        return 1
    except RuntimeError as error:
        logger.error("%s", error)
        return 1
    except (httpx2.HTTPError, SQLAlchemyError, OSError, ValueError, KeyError, TypeError) as error:
        logger.error("중단: %s. 연결 설정과 응답을 확인하세요.", type(error).__name__)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
