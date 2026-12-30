"""회원·태그 후보 색인. 단일 물리 인덱스를 채우며 별칭은 변경하지 않는다."""

import argparse
import json
import re
import sys
from pathlib import Path

import httpx2
from confluent_kafka import Consumer, KafkaException
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "services/sns/backend"))

from tmi_sns.common.event_log import client_config
from tmi_sns.core.config import settings
from tmi_sns.db.elasticsearch import connect
from tmi_sns.db.session import engine
from tmi_sns.modules.accounts.models import Profile, User
from tmi_sns.modules.posts.models import Hashtag

MAPPING = ROOT / "infra/elasticsearch/mappings/directory-v1.json"
OPS, POSTS = "tmi.ops.recorded.v1", "tmi.posts.changed.v1"
ACCOUNTS = {"account.created", "account.withdrawn", "account.nickname_changed"}


def prepare(client, index, create):
    spec = json.loads(MAPPING.read_text(encoding="utf-8"))
    if create:
        client.put("", json=spec).raise_for_status()
    actual = client.get("_mapping").raise_for_status().json()
    if set(actual) != {index} or actual[index]["mappings"] != spec["mappings"]:
        raise ValueError("물리 인덱스와 매핑을 확인하세요.")


def documents(db, kind, *conditions, limit=None):
    if kind == "tag":
        stmt = (
            select(Hashtag.id, Hashtag.name)
            .where(*conditions)
            .order_by(Hashtag.id)
            .limit(limit)
        )
        return [(i, {"kind": kind, "tag": name}) for i, name in db.execute(stmt)]
    stmt = (
        select(User.id, User.status, User.handle, Profile.nickname)
        .outerjoin(Profile, Profile.user_id == User.id)
        .where(*conditions)
        .order_by(User.id)
        .limit(limit)
    )
    return [
        (
            i,
            {"kind": "withdrawn"}
            if status == "withdrawn" or nickname is None
            else {
                "kind": kind,
                "handle": handle,
                "nickname": nickname,
                "check_collation": not re.fullmatch(r"[ -~가-힣]+", nickname),
            },
        )
        for i, status, handle, nickname in db.execute(stmt)
    ]


def store(client, kind, rows, seq=None):
    if not rows:
        return
    # 최초 적재는 아직 없는 문서만 만든다. 변경 이벤트는 동일 번호 재처리도 덮어쓰지 않는다.
    operation = "create" if seq is None else "index"
    version = {} if seq is None else {"version_type": "external", "version": seq + 1}
    lines = []
    for number, source in rows:
        lines.append(json.dumps({operation: {"_id": f"{kind}:{number}", **version}}))
        lines.append(json.dumps(source, ensure_ascii=False))
    response = client.post(
        "_bulk",
        content=("\n".join(lines) + "\n").encode(),
        headers={"Content-Type": "application/x-ndjson"},
    )
    items = response.raise_for_status().json()["items"]
    for (number, _), item in zip(rows, items, strict=True):
        result = item[operation]
        if result["_id"] != f"{kind}:{number}":
            raise ValueError("색인 응답 불일치")
        if (
            result["status"] == 409
            and result["error"]["type"] == "version_conflict_engine_exception"
        ):
            continue
        if result["status"] not in (200, 201):
            raise RuntimeError("문서 색인 실패")


def backfill(client, db_engine):
    for kind, model in (("user", User), ("tag", Hashtag)):
        after = 0
        with Session(db_engine) as db:
            until = db.scalar(select(func.max(model.id))) or 0
        while after < until:
            with Session(db_engine) as db:
                rows = documents(
                    db, kind, model.id > after, model.id <= until, limit=500
                )
            if not rows:
                break
            store(client, kind, rows)
            after = rows[-1][0]
    if client.post("_refresh").raise_for_status().json()["_shards"]["failed"]:
        raise RuntimeError("새로 고침 실패")


def apply_event(client, db_engine, topic, event):
    action = event["event_type"]
    if topic == OPS and action not in ACCOUNTS:
        return
    seq, number, payload = event["event_seq"], event["aggregate_id"], event["payload"]
    if type(seq) is not int or not 0 < seq < 2**63 - 1:
        raise ValueError("외부 버전 범위 오류")
    if type(number) is not int or not 0 < number < 2**64:
        raise ValueError("대상 번호 오류")
    with Session(db_engine) as db:
        if topic == OPS:
            if (
                event["schema_version"] != 1
                or event["aggregate_type"] != "user"
                or payload != {"user_id": number}
                or type(payload["user_id"]) is not int
            ):
                raise ValueError("회원 이벤트 불일치")
            kind = "user"
            rows = documents(db, kind, User.id == number) or [
                (number, {"kind": "withdrawn"})
            ]
        elif topic == POSTS:
            if (
                not action.startswith("post.")
                or event["schema_version"] != 2
                or event["aggregate_type"] != "post"
                or type(payload["post_id"]) is not int
                or payload["post_id"] != number
            ):
                raise ValueError("게시물 이벤트 불일치")
            kind = "tag"
            names = payload["tags"]
            if (
                not isinstance(names, list)
                or len(names) > 5
                or not all(isinstance(n, str) for n in names)
            ):
                raise ValueError("태그 목록 오류")
            rows = documents(db, kind, Hashtag.name.in_(names)) if names else []
        else:
            raise ValueError("지원하지 않는 토픽")
    store(client, kind, rows, seq)


def consume(client, db_engine, consumer):
    try:
        consumer.subscribe([OPS, POSTS])
        while True:
            record = consumer.poll(1)
            if record is None:
                continue
            if record.error():
                raise RuntimeError("Kafka 읽기 실패")
            apply_event(client, db_engine, record.topic(), json.loads(record.value()))
            committed = consumer.commit(message=record, asynchronous=False)
            if not committed or any(p.error for p in committed):
                raise RuntimeError("Kafka 완료 기록 실패")
    finally:
        consumer.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("create", "backfill", "consume"))
    parser.add_argument("--index", required=True)
    args = parser.parse_args()
    if not re.fullmatch(r"tmi-directory-v[1-9][0-9]*", args.index):
        parser.error("tmi-directory-v번호 형식의 물리 인덱스를 지정하세요.")
    if args.action != "create" and engine is None:
        parser.error("DATABASE_URL이 필요합니다.")
    if args.action == "consume" and not settings.kafka_bootstrap_servers:
        parser.error("KAFKA_BOOTSTRAP_SERVERS가 필요합니다.")
    try:
        with connect(args.index, timeout=30) as client:
            prepare(client, args.index, args.action == "create")
            if args.action == "backfill":
                backfill(client, engine)
            if args.action == "consume":
                consumer = Consumer(
                    client_config()
                    | {
                        "group.id": args.index,
                        "enable.auto.commit": False,
                        "enable.auto.offset.store": False,
                        "allow.auto.create.topics": False,
                        "auto.offset.reset": "earliest",
                        "log_level": 0,
                    }
                )
                consume(client, engine, consumer)
    except (
        httpx2.HTTPError,
        KafkaException,
        SQLAlchemyError,
        RuntimeError,
        TypeError,
        ValueError,
        KeyError,
        AttributeError,
        OSError,
    ) as exc:
        # DB·Kafka·ES 예외 본문에 인증값이나 개인정보가 포함될 수 있다.
        print(f"회원·태그 색인 중단 ({type(exc).__name__})", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
