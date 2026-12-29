"""행동 이벤트를 Outbox에 쓸 때 MariaDB가 늘어나는 양을 격리 컨테이너에서 잰다.

  tests/backend/.venv/bin/python infra/debezium/tests/binlog_load.py [건수]

FastAPI 수집과 같은 모양의 post.exposed를 한 건씩 커밋한다(accept_activity). 이어서 Python
발행기의 확인 기록(UPDATE published_at, 200건씩)과 보관 정리(DELETE, 1000건씩)를 같은 크기로
실행해 binlog 증가량을 나눠 보여 준다. 처리량·지연은 이 PC 기준이라 운영 수치가 아니다.
"""

import json
import os
import subprocess
import sys
import time
from datetime import UTC, datetime
from uuid import uuid4

from isolated import PASSWORD, ROOT, RUN, docker, free_port, until

COUNT = int(sys.argv[1]) if len(sys.argv) > 1 else 2000


def main() -> int:
    port = free_port()
    name = f"tmi-binlog-maria-{RUN}"
    docker(
        "run",
        "-d",
        "--rm",
        "--pull=never",
        "--name",
        name,
        "-p",
        f"127.0.0.1:{port}:3306",
        "-e",
        f"MARIADB_ROOT_PASSWORD={PASSWORD}",
        "-v",
        f"{ROOT / 'database/schema/install.sql'}:/install.sql:ro",
        "mariadb:10.11.14",
        "--log-bin=binlog",
        "--binlog-format=ROW",
        "--binlog-row-image=FULL",
        "--server-id=1",
        "--default-time-zone=+00:00",
    )
    try:
        sql = ["exec", "-i", name, "mariadb", "-uroot", f"-p{PASSWORD}", "-N"]
        until(lambda: docker(*sql, "-e", "SELECT 1") == "1", "MariaDB 기동 실패")
        load = f"mariadb -uroot -p{PASSWORD} < /install.sql"
        subprocess.run(
            ["docker", "exec", "-i", name, "sh", "-c", load],
            check=True,
            timeout=120,
        )
        return measure(sql, port)
    finally:
        subprocess.run(["docker", "stop", "-t", "3", name], capture_output=True, timeout=60)


def binlog(sql) -> int:
    """지금까지 쓴 binlog 바이트 합계"""
    rows = docker(*sql, "-e", "SHOW BINARY LOGS").splitlines()
    return sum(int(line.split()[1]) for line in rows)


def measure(sql, port) -> int:
    os.environ["DATABASE_URL"] = (
        f"mysql+pymysql://root:{PASSWORD}@127.0.0.1:{port}/tmi?charset=utf8mb4"
    )
    sys.path.insert(0, str(ROOT / "services/sns/backend"))
    from sqlalchemy import delete, select, update
    from sqlalchemy.orm import Session

    from tmi_sns.common.outbox import accept_activity
    from tmi_sns.db.session import engine
    from tmi_sns.modules.events.models import EventOutbox

    example = json.loads(
        (ROOT / "contracts/events/examples/post.exposed.v1.json").read_text(encoding="utf-8")
    )
    start = binlog(sql)
    began = time.monotonic()
    with Session(engine) as db:
        for _ in range(COUNT):
            message = example | {"event_id": str(uuid4())}
            assert accept_activity(db, message)
    seconds = time.monotonic() - began
    inserted = binlog(sql) - start
    stored = {"activity_event": example}
    payload = len(json.dumps(stored, ensure_ascii=False, separators=(",", ":")).encode())

    docker(*sql, "-e", "ANALYZE TABLE tmi.event_outbox")
    size = docker(
        *sql,
        "-e",
        (
            "SELECT DATA_LENGTH, INDEX_LENGTH FROM information_schema.TABLES "
            "WHERE TABLE_SCHEMA='tmi' AND TABLE_NAME='event_outbox'"
        ),
    ).split()

    start = binlog(sql)
    with Session(engine) as db:
        ids = list(db.scalars(select(EventOutbox.id).order_by(EventOutbox.id)))
        for offset in range(0, len(ids), 200):
            db.execute(
                update(EventOutbox)
                .where(EventOutbox.id.in_(ids[offset : offset + 200]))
                .values(published_at=datetime.now(UTC).replace(tzinfo=None))
            )
            db.commit()
    acked = binlog(sql) - start

    start = binlog(sql)
    with Session(engine) as db:
        for offset in range(0, len(ids), 1000):
            db.execute(delete(EventOutbox).where(EventOutbox.id.in_(ids[offset : offset + 1000])))
            db.commit()
    deleted = binlog(sql) - start

    print(f"post.exposed {COUNT}건, payload 텍스트 {payload}바이트")
    rate = COUNT / seconds
    print(f"INSERT(건마다 커밋) binlog {inserted / COUNT:.0f}바이트/건, {rate:.0f}건/초(이 PC)")
    data, index = int(size[0]) / COUNT, int(size[1]) / COUNT
    print(f"테이블 데이터 {data:.0f}바이트/건, 색인 {index:.0f}바이트/건")
    print(f"UPDATE published_at(200건씩) binlog {acked / COUNT:.0f}바이트/건")
    print(f"DELETE(1000건씩) binlog {deleted / COUNT:.0f}바이트/건")
    return 0


if __name__ == "__main__":
    sys.exit(main())
