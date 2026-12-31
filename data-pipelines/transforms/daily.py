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
KEEP = timedelta(days=30)  # MongoDB가 원본을 두는 기간(ingestion/mongodb/activity.py)
SIMULATED = "feed0257"  # 시뮬레이터가 만든 이벤트의 session_id 앞부분
# 서버가 피드·광고·검색 결과를 내보낸 기록은 회원 활동에서 제외한다.
SERVED = ("ad.served", "feed.served", "search.served")
FAKE_IDS = 9_000_000_000  # simulation/events가 지어낸 회원 번호는 여기부터다.


def fake(session: str = "session_id", user: str = "user_id") -> str:
    """DB에 없는 회원의 시험 기록을 고르는 Spark SQL 조건.

    가입해서 쓰는 가상 회원도 session_id가 같게 시작하지만, 통계에는 실제 회원처럼 센다.
    """
    return (
        f"(coalesce({session}, '') LIKE '{SIMULATED}%' "
        f"AND coalesce({user}, {FAKE_IDS}) >= {FAKE_IDS})"
    )


def utcnow() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def yesterday() -> date:
    """한국 시간으로 이미 끝난 마지막 날."""
    return (utcnow() + KST).date() - timedelta(days=1)


def bounds(day: date) -> tuple[datetime, datetime]:
    """한국 시간 하루의 시작과 끝(UTC)."""
    start = datetime(day.year, day.month, day.day, tzinfo=UTC) - KST
    return start, start + timedelta(days=1)


def read_file(path: Path) -> Iterator[dict]:
    """한 줄에 메시지 하나인 파일."""
    with path.open(encoding="utf-8") as lines:
        for line in lines:
            if line.strip():
                yield json.loads(line)


def plain(value):
    """번호는 BSON Decimal128로 저장돼 있다. 그대로 두면 회원 번호를 정수로 알아보지 못한다."""
    return int(value.to_decimal()) if hasattr(value, "to_decimal") else value


def from_document(document: dict) -> dict:
    """컨슈머가 저장한 문서를 Kafka 메시지 모양으로 되돌린다. user_id는 payload 밖에 있다."""
    payload = {name: plain(value) for name, value in document["payload"].items()}
    event = {
        "event_id": document["_id"],
        "event_type": document["event_type"],
        "occurred_at": document["occurred_at"].isoformat(),
        "payload": payload | {"user_id": plain(document["user_id"])},
    }
    if "session_id" in document:
        event["session_id"] = document["session_id"]
    return event


def read_mongo(collection, day: date, kinds: tuple[str, ...]) -> Iterator[dict]:
    """그날의 이벤트. 원본이 지워지기 시작한 날은 줄어든 결과로 덮어쓰지 않게 거절한다."""
    first, end = bounds(day)
    if first + KEEP <= datetime.now(UTC):
        raise SystemExit(f"{day}의 원본은 {KEEP.days}일이 지나 지워졌을 수 있어 계산하지 않습니다.")
    query = {"event_type": {"$in": list(kinds)}, "occurred_at": {"$gte": first, "$lt": end}}
    fields = ("event_type", "occurred_at", "user_id", "session_id", "payload")
    yield from map(from_document, collection.find(query, dict.fromkeys(fields, 1)))


def stored_events(day: date, kinds: tuple[str, ...]) -> Iterator[dict]:
    from pymongo import MongoClient

    with MongoClient(os.environ["MONGODB_URI"], tz_aware=True) as client:
        yield from read_mongo(client["tmi"]["user_activities"], day, kinds)


def events_of(
    events: Iterable[dict],
    day: date,
    kinds: tuple[str, ...],
    simulated: bool = False,
    virtual: bool = False,
) -> Iterator[tuple[datetime, dict]]:
    """그날의 이벤트를 (일어난 시각, 이벤트)로 준다. 같은 이벤트가 두 번 와도 한 번만 준다.

    simulated면 시뮬레이터가 만든 것만, virtual이면 실제 기록에 가입한 가상 회원의 것을 더해 준다.
    """
    start, end = bounds(day)
    seen: set[str] = set()
    for event in events:
        if event["event_type"] not in kinds:
            continue
        # 서버가 만든 이벤트에는 session_id가 없다.
        made = event.get("session_id", "").startswith(SIMULATED)
        if made and virtual and not simulated:
            made = (event["payload"].get("user_id") or FAKE_IDS) >= FAKE_IDS  # fake()와 같다.
        if made != simulated:
            continue
        at = datetime.fromisoformat(event["occurred_at"])
        if start <= at < end and event["event_id"] not in seen:
            seen.add(event["event_id"])
            yield at, event


@contextmanager
def recorded(engine: Engine, job: str, day: date, *, backfill: bool = False) -> Iterator[dict]:
    """실행을 pipeline_runs에 남긴다. 안에서 run["rows"]에 쓴 행 수를 넣는다."""
    run = {"rows": 0}
    # 날짜 지정 실행과 지연 기록의 자동 재계산 모두 재처리로 남긴다.
    again = backfill or os.environ.get("IS_BACKFILL") == "1"
    with engine.begin() as db:
        run_id = db.execute(
            text(
                "INSERT INTO tmi_admin.pipeline_runs "
                "(job, partition_dt, is_backfill, status, rows_written, started_at) "
                "VALUES (:job, :day, :again, 'running', 0, :now)"
            ),
            {"job": job, "day": day, "again": again, "now": utcnow()},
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
                    "UPDATE tmi_admin.pipeline_runs SET status = :status, "
                    "rows_written = :rows, ended_at = :now WHERE id = :id"
                ),
                {"status": status, "rows": rows, "now": utcnow(), "id": run_id},
            )


def session(name: str):
    from pyspark.sql import SparkSession

    spark = (
        SparkSession.builder.appName(name)
        .config("spark.sql.session.timeZone", "UTC")
        .config("spark.sql.shuffle.partitions", "4")
        .getOrCreate()
    )
    spark.sparkContext.setLogLevel("WARN")
    return spark


def asked_day(doc: str, note: str = "한국 시간 날짜. 없으면 어제") -> date | None:
    """--date로 받은 날. 없으면 None. 끝나지 않은 날은 거절한다."""
    parser = ArgumentParser(description=doc.splitlines()[0])
    parser.add_argument("--date", type=date.fromisoformat, help=note)
    day = parser.parse_args().date
    if day and day > yesterday():
        raise SystemExit("아직 끝나지 않은 날은 계산하지 않습니다.")
    return day


@contextmanager
def batch(job: str, day: date, app: str) -> Iterator[tuple[dict, object, Engine]]:
    """실행을 기록하며 Spark를 켠다. (기록, spark, DB)를 준다.

    실패하면 세션을 직접 닫지 않는다. 먼저 닫으면 YARN이 실패한 작업을 성공으로 적을 수 있다.
    """
    engine = create_engine(os.environ["ANALYTICS_DATABASE_URL"])
    with recorded(engine, job, day) as run:
        spark = session(app)
        yield run, spark, engine
        spark.stop()


def insert(db: Connection, table: str, columns: tuple[str, ...], rows: list[dict]) -> None:
    statement = text(
        f"INSERT INTO tmi_admin.{table} ({', '.join(columns)}) "
        f"VALUES ({', '.join(':' + name for name in columns)})"
    )
    for first in range(0, len(rows), 1000):
        db.execute(statement, rows[first : first + 1000])


def no_events(day: date) -> SystemExit:
    """입력을 잘못 넣었을 때 이미 계산한 날을 지우지 않는다."""
    return SystemExit(f"{day}의 이벤트가 없습니다. 저장된 결과는 바꾸지 않았습니다.")


def start(
    parser: ArgumentParser, kinds: tuple[str, ...]
) -> tuple[Namespace, Engine, Iterator[dict]]:
    last = yesterday()
    parser.add_argument(
        "--date", type=date.fromisoformat, default=last, help="한국 시간 날짜. 없으면 어제"
    )
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--file", type=Path)
    source.add_argument("--mongo", action="store_true", help="접속 주소는 환경 변수 MONGODB_URI")
    args = parser.parse_args()
    if args.date > last:
        raise SystemExit("아직 끝나지 않은 날은 계산하지 않습니다.")
    events = stored_events(args.date, kinds) if args.mongo else read_file(args.file)
    return args, create_engine(os.environ["ANALYTICS_DATABASE_URL"]), events


def show(day: date, result: dict[str, int]) -> None:
    print(day, ", ".join(f"{name} {count:,}" for name, count in result.items()))
