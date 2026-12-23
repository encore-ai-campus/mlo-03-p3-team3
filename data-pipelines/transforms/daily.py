"""하루 단위 집계가 함께 쓰는 부분: 입력 읽기, 날짜, 실행 기록."""

import json
import os
from argparse import ArgumentParser, Namespace
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Connection, Engine

KST = timedelta(hours=9)
SIMULATED = "feed0257"  # simulation/events가 만든 이벤트의 session_id 앞부분


def utcnow() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def bounds(day: date) -> tuple[datetime, datetime]:
    """한국 시간 하루의 시작과 끝(UTC)."""
    start = datetime(day.year, day.month, day.day, tzinfo=UTC) - KST
    return start, start + timedelta(days=1)


def read_file(path: Path) -> Iterator[dict]:
    """한 줄에 메시지 하나인 파일. MongoDB 저장 형식(#251)이 정해지면 같은 모양의 함수를 더한다."""
    with path.open(encoding="utf-8") as lines:
        for line in lines:
            if line.strip():
                yield json.loads(line)


def events_of(
    events: Iterable[dict], day: date, kinds: tuple[str, ...], simulated: bool = False
) -> Iterator[tuple[datetime, dict]]:
    """그날의 이벤트를 (일어난 시각, 이벤트)로 준다. 같은 이벤트가 두 번 와도 한 번만 준다."""
    start, end = bounds(day)
    seen: set[str] = set()
    for event in events:
        if event["event_type"] not in kinds:
            continue
        # 가상 데이터와 실제 데이터를 섞지 않는다. 서버가 만든 이벤트에는 session_id가 없다.
        if event.get("session_id", "").startswith(SIMULATED) != simulated:
            continue
        at = datetime.fromisoformat(event["occurred_at"])
        if start <= at < end and event["event_id"] not in seen:
            seen.add(event["event_id"])
            yield at, event


@contextmanager
def recorded(engine: Engine, job: str, day: date) -> Iterator[dict]:
    """실행을 pipeline_runs에 남긴다. 안에서 run["rows"]에 쓴 행 수를 넣는다."""
    run = {"rows": 0}
    with engine.begin() as db:
        run_id = db.execute(
            text(
                "INSERT INTO tmi_analytics.pipeline_runs "
                "(job, partition_dt, is_backfill, status, rows_written, started_at) "
                "VALUES (:job, :day, 0, 'running', 0, :now)"
            ),
            {"job": job, "day": day, "now": utcnow()},
        ).lastrowid
    status = "failed"
    try:
        yield run
        status = "success"
    finally:
        rows = run["rows"] if status == "success" else 0
        with engine.begin() as db:
            db.execute(
                text(
                    "UPDATE tmi_analytics.pipeline_runs SET status = :status, "
                    "rows_written = :rows, ended_at = :now WHERE id = :id"
                ),
                {"status": status, "rows": rows, "now": utcnow(), "id": run_id},
            )


def insert(db: Connection, table: str, columns: tuple[str, ...], rows: list[dict]) -> None:
    statement = text(
        f"INSERT INTO tmi_analytics.{table} ({', '.join(columns)}) "
        f"VALUES ({', '.join(':' + name for name in columns)})"
    )
    for first in range(0, len(rows), 1000):
        db.execute(statement, rows[first : first + 1000])


def no_events(day: date) -> SystemExit:
    """입력을 잘못 넣었을 때 이미 계산한 날을 지우지 않는다."""
    return SystemExit(f"{day}의 이벤트가 없습니다. 저장된 결과는 바꾸지 않았습니다.")


def start(parser: ArgumentParser) -> tuple[Namespace, Engine]:
    parser.add_argument("--date", type=date.fromisoformat, required=True, help="한국 시간 날짜")
    parser.add_argument("--file", type=Path, required=True)
    args = parser.parse_args()
    if args.date >= (datetime.now(UTC) + KST).date():
        raise SystemExit("아직 끝나지 않은 날은 계산하지 않습니다.")
    return args, create_engine(os.environ["ANALYTICS_DATABASE_URL"])


def show(day: date, result: dict[str, int]) -> None:
    print(day, ", ".join(f"{name} {count:,}" for name, count in result.items()))
