"""검색별 Gold에서 5분 안에 바꿔 찾은 검색어 쌍의 하루 고유 회원 수만 집계한다."""

import os
import unicodedata
from argparse import ArgumentParser
from datetime import date, datetime

from ad_mart import session
from daily import FAKE_IDS, insert, recorded, show, utcnow, yesterday
from keyword_gap_daily import PRIVATE
from lake import Lake
from late import redo
from search_quality_hourly import FACT, GOLD_JOB, targets
from search_schedule import scheduled_date
from sqlalchemy import bindparam, create_engine, text
from sqlalchemy.engine import Connection, Engine
from trend_daily import MIN_PEOPLE, local_day

JOB = "search_reformulations_daily"
COLUMNS = ("day", "keyword_id", "requery_keyword_id", "unique_searchers", "computed_at")
APPROVED = text(
    "SELECT id, normalized FROM tmi.search_keywords "
    "WHERE id IN :ids AND review_status='approved'"
).bindparams(bindparam("ids", expanding=True))


def aggregate(facts, day: date) -> list[dict]:
    """#449가 같은 회원의 첫 변경을 0초 초과·5분 미만으로 연결했다. 시간만으로 다시 잇지 않는다."""
    from pyspark.sql import functions as F

    # 같은 검색 번호의 완전한 재전송은 한 번만, 회원이나 방향이 다른 번호는 제외한다.
    evidence = F.struct("user_id", "keyword_id", "requery_keyword_id", "searched_at")
    pairs = (
        facts.where("trim(search_id) <> ''")
        .groupBy("search_id")
        .agg(F.min(evidence).alias("first"), F.max(evidence).alias("last"))
        .where(F.col("first") == F.col("last"))
        .select("first.*")
        .where(local_day(F.col("searched_at")) == day)
        .where(f"user_id > 0 AND user_id < {FAKE_IDS}")
        .where(
            "keyword_id > 0 AND requery_keyword_id > 0 AND keyword_id <> requery_keyword_id"
        )
        .groupBy("keyword_id", "requery_keyword_id")
        .agg(F.countDistinct("user_id").alias("unique_searchers"))
        .where(F.col("unique_searchers") >= MIN_PEOPLE)
    )
    return [row.asDict() for row in pairs.collect()]


def public_pairs(db: Connection, rows: list[dict]) -> list[dict]:
    """두 검색어 모두 현재 공개 가능해야 한다. 사전의 원문은 집계에 넣지 않는다."""
    ids = sorted(
        {key for row in rows for key in (row["keyword_id"], row["requery_keyword_id"])}
    )
    approved = set()
    for start in range(0, len(ids), 1000):
        for key, word in db.execute(APPROVED, {"ids": ids[start : start + 1000]}):
            term = unicodedata.normalize("NFKC", word).strip()
            if term and not term.startswith("#") and not PRIVATE.search(term):
                approved.add(key)
    return [
        row
        for row in rows
        if row["keyword_id"] in approved and row["requery_keyword_id"] in approved
    ]


def save(
    engine: Engine, day: date, rows: list[dict], now: datetime, *, source=None
) -> int:
    """심사를 다시 확인한 뒤 한 날짜만 교체한다. 삽입 실패 시 삭제도 함께 취소된다."""
    for row in rows:
        origin, target = row["keyword_id"], row["requery_keyword_id"]
        if (
            origin == target
            or min(origin, target) <= 0
            or row["unique_searchers"] < MIN_PEOPLE
        ):
            raise ValueError("공개 가능한 재검색 쌍만 저장할 수 있습니다.")
    lock = source is not None and engine.dialect.name in {"mysql", "mariadb"}
    if lock:
        # 마지막 검사에서 이 트랜잭션 도중 완료된 Gold 재계산까지 볼 수 있어야 한다.
        engine = engine.execution_options(isolation_level="READ COMMITTED")
    with engine.begin() as db:
        if lock:
            # 날짜·작업별 인덱스가 없으므로 같은 Gold 실행 한 행만 잠가 재처리를 직렬화한다.
            db.execute(
                text("SELECT id FROM tmi_admin.pipeline_runs WHERE id=:id FOR UPDATE"),
                {"id": source.id},
            ).first()
        approved = public_pairs(db, rows)
        db.execute(text(f"DELETE FROM tmi_admin.{JOB} WHERE day=:day"), {"day": day})
        insert(
            db,
            JOB,
            COLUMNS,
            [row | {"day": day, "computed_at": now} for row in approved],
        )
        if source is not None and latest(db, day) != source:
            raise SystemExit(f"{day} 집계 중 search_daily가 바뀌었습니다.")
    return len(approved)


def latest(db: Connection, day: date):
    return db.execute(
        text(
            "SELECT id, status, rows_written FROM tmi_admin.pipeline_runs "
            "WHERE job=:job AND partition_dt=:day ORDER BY id DESC LIMIT 1"
        ),
        {"job": GOLD_JOB, "day": day},
    ).first()


def build(lake: Lake, engine: Engine, day: date) -> int:
    with engine.connect() as db:
        source = latest(db, day)
    if not source or source.status != "success" or not lake.has(FACT, day):
        raise SystemExit(f"{day} search_daily의 성공 기록과 _SUCCESS를 확인하세요.")
    facts = lake.read(FACT, [day])
    if facts.count() != source.rows_written:
        raise SystemExit(f"{day} search_daily와 실제 검색 수가 일치하지 않습니다.")
    rows = aggregate(facts, day)
    return save(engine, day, rows, utcnow(), source=source)


def main() -> None:
    parser = ArgumentParser(description=__doc__)
    parser.add_argument(
        "--date", type=date.fromisoformat, help="이 한국 시간 날짜만 재집계"
    )
    args = parser.parse_args()
    last = yesterday()
    day = args.date or last
    if day > last:
        raise SystemExit("아직 끝나지 않은 날은 계산하지 않습니다.")
    engine = create_engine(os.environ["ANALYTICS_DATABASE_URL"])
    spark = session(f"tmi-search-reformulations-daily {day}")
    try:
        lake = Lake(spark, os.environ["LAKE_DIR"])
        with recorded(engine, JOB, day) as run:
            run["rows"] = build(lake, engine, day)
            show(day, {JOB: run["rows"]})
        scheduled = scheduled_date(args.date, last)
        if not args.date or scheduled:
            redo(
                engine,
                JOB,
                targets(engine, day, job=JOB, scheduled=scheduled),
                lambda past: build(lake, engine, past),
            )
    finally:
        spark.stop()


if __name__ == "__main__":
    main()
