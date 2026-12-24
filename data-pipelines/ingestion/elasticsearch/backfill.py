"""공개 게시물 일괄 색인. 기존 문서는 같은 ID로 덮어쓰고 삭제·별칭 전환은 하지 않는다."""

import argparse
import json
import sys
import time
from pathlib import Path

import httpx2
from sqlalchemy import func, select
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "services/sns/backend"))

from tmi_sns.core.config import settings
from tmi_sns.db import elasticsearch
from tmi_sns.db.session import engine
from tmi_sns.modules.posts.models import Post

MAPPING = Path(__file__).resolve().parents[3] / "infra/elasticsearch/mappings/posts-v1.json"
RETRYABLE = {429, 502, 503, 504}


def prepare(client: httpx2.Client, index: str, create: bool) -> None:
    spec = json.loads(MAPPING.read_text(encoding="utf-8"))
    if create:
        client.put("", json=spec).raise_for_status()
    # ES의 자동 생성으로 분석기 없는 인덱스가 생기거나 별칭에 쓰지 않도록 확인한다.
    result = client.get("_mapping").raise_for_status().json()
    if not isinstance(result, dict) or set(result) != {index}:
        raise RuntimeError("별칭 대신 단일 물리 인덱스의 매핑을 확인하세요.")
    properties = result[index]["mappings"]["properties"]
    for name, expected in spec["mappings"]["properties"].items():
        actual = properties.get(name, {})
        if any(actual.get(k) != expected.get(k) for k in ("type", "analyzer")):
            raise RuntimeError(f"물리 인덱스의 {name} 매핑을 확인하세요.")


def documents(db: Session, *conditions, limit: int | None = None) -> list[dict]:
    """조건에 맞는 공개 글을 색인 문서로 만든다."""
    rows = db.execute(
        select(
            Post.id,
            Post.author_id,
            Post.status,
            Post.created_at,
            Post.title,
            Post.content,
        )
        .where(Post.status == "active", *conditions)
        .order_by(Post.id)
        .limit(limit)
    )
    return [
        {
            "post_id": row.id,
            "author_id": row.author_id,
            "status": row.status,
            "created_at": row.created_at.isoformat(timespec="milliseconds") + "Z",
            "title": row.title,
            "content": row.content,
        }
        for row in rows
    ]


def read_batch(db: Session, after_id: int, until_id: int, batch_size: int) -> list[dict]:
    return documents(db, Post.id > after_id, Post.id <= until_id, limit=batch_size)


def bulk(client: httpx2.Client, documents: list[dict]) -> None:
    pending = documents
    for attempt in range(3):
        if attempt:
            time.sleep(2 ** (attempt - 1))
        lines = []
        for doc in pending:
            lines.append(json.dumps({"index": {"_id": str(doc["post_id"])}}))
            lines.append(json.dumps(doc, ensure_ascii=False))
        try:
            response = client.post(
                "_bulk",
                content=("\n".join(lines) + "\n").encode(),
                headers={"Content-Type": "application/x-ndjson"},
            )
        except httpx2.TransportError:
            if attempt == 2:
                raise
            continue
        if response.status_code in RETRYABLE and attempt < 2:
            continue
        items = response.raise_for_status().json()["items"]
        retry = []
        for doc, item in zip(pending, items, strict=True):
            result = item["index"]
            status = result["status"]
            if result["_id"] != str(doc["post_id"]):
                raise RuntimeError("Bulk 응답의 문서 ID가 일치하지 않습니다.")
            if status in RETRYABLE and attempt < 2:
                retry.append(doc)
            elif status not in (200, 201):
                raise RuntimeError(f"게시물 {doc['post_id']} 색인 실패 (HTTP {status})")
        if not retry:
            return
        pending = retry


def backfill(client: httpx2.Client, db_engine: Engine, batch_size: int, after_id: int) -> int:
    # 시작할 때 상한을 고정하고 ES 요청 중에는 DB 커넥션을 붙잡지 않는다.
    with Session(db_engine) as db:
        until_id = db.scalar(select(func.max(Post.id))) or 0
    total = 0
    while after_id < until_id:
        with Session(db_engine) as db:
            batch = read_batch(db, after_id, until_id, batch_size)
        if not batch:
            break
        bulk(client, batch)
        total += len(batch)
        after_id = batch[-1]["post_id"]
        print(f"누적 {total}건, 마지막 성공 ID {after_id}", flush=True)
    refresh = client.post("_refresh").raise_for_status().json()
    if refresh["_shards"]["failed"] != 0:
        raise RuntimeError("색인 후 새로 고침에 실패했습니다. 샤드 상태를 확인하세요.")
    return total


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--index", default=settings.elasticsearch_post_index, help="색인할 물리 인덱스"
    )
    parser.add_argument("--create-index", action="store_true", help="새 인덱스 생성 후 적재")
    parser.add_argument("--after-id", type=int, default=0, help="마지막 성공 ID 다음부터 재개")
    parser.add_argument("--batch-size", type=int, default=500)
    args = parser.parse_args()
    if not 1 <= args.batch_size <= 1000 or not 0 <= args.after_id < 2**64:
        parser.error("--batch-size는 1~1000, --after-id는 0 이상의 게시물 ID여야 합니다.")
    if args.create_index and args.after_id:
        parser.error("새 인덱스는 처음부터 적재하세요.")
    if engine is None:
        parser.error("DATABASE_URL을 설정하세요.")
    if not settings.elasticsearch_url:
        parser.error("ELASTICSEARCH_URL을 설정하세요.")
    try:
        with elasticsearch.connect(args.index, timeout=30) as client:
            prepare(client, args.index, args.create_index)
            total = backfill(client, engine, args.batch_size, args.after_id)
    except httpx2.HTTPStatusError as exc:
        print(
            f"Elasticsearch 요청 실패 (HTTP {exc.response.status_code})",
            file=sys.stderr,
        )
        return 1
    except RuntimeError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    except (
        httpx2.HTTPError,
        SQLAlchemyError,
        ValueError,
        KeyError,
        TypeError,
        OSError,
    ) as exc:
        print(
            f"일괄 색인 실패 ({type(exc).__name__}). 연결 설정과 응답을 확인하세요.",
            file=sys.stderr,
        )
        return 1
    print(f"{args.index} 공개 게시물 {total}건 색인 완료")
    return 0


if __name__ == "__main__":
    sys.exit(main())
