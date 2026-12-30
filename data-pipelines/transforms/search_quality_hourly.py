"""검색별 Gold에서 검색 시작 시간·검색어별 품질 지표의 분자와 분모를 저장한다."""

import os
from argparse import ArgumentParser
from datetime import date, datetime, timedelta

from ad_mart import session
from daily import bounds, insert, recorded, show, utcnow, yesterday
from lake import MART, Lake
from lake_daily import LATE_DAYS, save_checks
from late import redo
from quality import missing_in_db
from search_schedule import scheduled_date, successful_updates
from sqlalchemy import DateTime, create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError

JOB = "search_quality_hourly"
GOLD_JOB = "search_daily"
FACT = f"{MART}/fact_search"
COLUMNS = (
    "bucket_start",
    "keyword_id",
    "searches",
    "zero_results",
    "clicks",
    "clicked_searches",
    "reacted_searches",
    "is_provisional",
    "computed_at",
)
SPAN = "bucket_start >= :start AND bucket_start < :end"


def targets(
    engine: Engine, day: date, *, job: str = JOB, scheduled: bool = False
) -> list[date]:
    """최근 지연 허용 기간과 자정 직전 하루에서, 각 작업이 성공한 뒤 Gold를 다시 만든 날."""
    query = text(
        "SELECT partition_dt FROM tmi_admin.pipeline_runs "
        "WHERE job IN (:gold, :job) AND partition_dt >= :first AND partition_dt < :day "
        "GROUP BY partition_dt HAVING MAX(CASE WHEN job = :gold THEN id ELSE 0 END) > "
        "MAX(CASE WHEN job = :job AND status = 'success' THEN id ELSE 0 END) "
        "ORDER BY partition_dt"
    )
    first = day - timedelta(days=LATE_DAYS + 1)
    with engine.connect() as db:
        days = db.scalars(
            query, {"gold": GOLD_JOB, "job": job, "first": first, "day": day}
        )
        changed = [date.fromisoformat(str(past)) for past in days]
    return successful_updates(engine, job, changed) if scheduled else changed


def aggregate(
    facts, day: date, expected: int, checks: dict | None = None
) -> list[dict]:
    """유효한 검색 한 건이 Gold 한 행이어야 한다. 비율을 미리 계산하지 않는다."""
    from pyspark.sql import functions as F

    start, end = (at.strftime("%Y-%m-%d %H:%M:%S") for at in bounds(day))
    invalid = F.expr(
        "search_id IS NULL OR trim(search_id) = '' OR keyword_id IS NULL OR keyword_id <= 0 "
        "OR searched_at IS NULL "
        f"OR searched_at < TIMESTAMP'{start}' OR searched_at >= TIMESTAMP'{end}' "
        "OR result_count IS NULL OR result_count < 0 OR is_zero_result IS NULL "
        "OR is_zero_result <> (result_count = 0) OR click_count IS NULL OR click_count < 0 "
        "OR is_reacted IS NULL OR (is_reacted AND click_count = 0) OR is_final IS NULL"
    )
    check = facts.agg(
        F.count("*").alias("n"),
        F.countDistinct("search_id").alias("ids"),
        F.count_if(invalid).alias("bad"),
    ).first()
    if checks is not None:
        checks.update(
            {
                "DQ-U09": check.n - check.ids,
                "DQ-C09": abs(check.n - expected),
                "DQ-S14": check.bad,
            }
        )
    if check.bad or not check.n or check.n != check.ids or check.n != expected:
        raise SystemExit(
            f"{day} 검색별 Gold 오류. 실행 기록 {expected}건, 입력 {check.n}건, "
            f"고유 번호 {check.ids}건, 잘못된 행 {check.bad}건"
        )

    # 시작할 때 결과가 없던 검색은 탭을 바꿔 눌러도 클릭률·반응률에서는 제외한다.
    clicked = ~F.col("is_zero_result") & (F.col("click_count") > 0)
    hour = F.date_format(F.date_trunc("hour", "searched_at"), "yyyy-MM-dd HH:mm:ss")
    grouped = facts.groupBy(hour.alias("bucket_start"), "keyword_id").agg(
        F.count("*").alias("searches"),
        F.count_if("is_zero_result").alias("zero_results"),
        F.sum("click_count").alias("clicks"),
        F.count_if(clicked).alias("clicked_searches"),
        F.count_if(clicked & F.col("is_reacted")).alias("reacted_searches"),
        F.bool_or(~F.col("is_final")).alias("is_provisional"),
    )
    # UTC 시각을 그대로 DB에 넣는다. Spark timestamp를 직접 받으면 호스트 시간대로 바뀐다.
    return [
        row.asDict() | {"bucket_start": datetime.fromisoformat(row.bucket_start)}
        for row in grouped.collect()
    ]


def save(
    engine: Engine,
    day: date,
    rows: list[dict],
    now: datetime,
    checks: dict | None = None,
) -> int:
    """입력 누락이나 확정값의 잠정 전환을 막고 한국 시간 하루를 한 트랜잭션으로 바꾼다."""
    start, end = (at.replace(tzinfo=None) for at in bounds(day))
    span = {"start": start, "end": end}
    if not rows:
        raise SystemExit(f"{day} 검색 품질 입력이 없습니다.")
    keys = set()
    final = set()
    for row in rows:
        at = row["bucket_start"]
        key = (at, row["keyword_id"])
        if (
            key in keys
            or not start <= at < end
            or at != at.replace(minute=0, second=0, microsecond=0)
            or row["keyword_id"] <= 0
            or not 0 <= row["zero_results"] <= row["searches"]
            or row["searches"] <= 0
            or not 0 <= row["reacted_searches"] <= row["clicked_searches"]
            or row["clicked_searches"]
            > min(row["clicks"], row["searches"] - row["zero_results"])
        ):
            if checks is not None:
                checks["DQ-S14"] = 1
                save_checks(engine, day, checks)
            raise SystemExit(
                f"{day} 검색 품질 집계의 키 또는 분자·분모가 잘못되었습니다."
            )
        keys.add(key)
        if not row["is_provisional"]:
            final.add(key)

    with engine.begin() as db:
        if len(final) < len(rows):
            query = (
                "SELECT bucket_start, keyword_id FROM tmi_admin.search_quality_hourly "
                f"WHERE {SPAN} AND is_provisional = 0"
            )
            if db.dialect.name in {"mysql", "mariadb"}:
                query += " FOR UPDATE"
            before = db.execute(text(query).columns(bucket_start=DateTime()), span)
            if any((at, keyword) not in final for at, keyword in before):
                raise SystemExit(f"{day} 잠정 집계가 기존 확정값을 바꿀 수 없습니다.")
        db.execute(
            text(f"DELETE FROM tmi_admin.search_quality_hourly WHERE {SPAN}"), span
        )
        insert(db, JOB, COLUMNS, [row | {"computed_at": now} for row in rows])
        # 재처리 도중 쓰기에 실패하면 기존 경고도 그대로 보존한다.
        if checks:
            save_checks(db, day, checks)
    return len(rows)


def build(lake: Lake, engine: Engine, day: date) -> int:
    query = text(
        "SELECT status, rows_written FROM tmi_admin.pipeline_runs "
        "WHERE job = :job AND partition_dt = :day ORDER BY id DESC LIMIT 1"
    )
    with engine.connect() as db:
        source = db.execute(query, {"job": GOLD_JOB, "day": day}).first()
    if not source or source.status != "success":
        raise SystemExit(f"{day}의 search_daily 마지막 실행이 성공했는지 확인하세요.")
    if not lake.has(FACT, day):
        save_checks(engine, day, {"DQ-C09": None})
        raise SystemExit(f"{day} 검색별 Gold에 _SUCCESS가 없습니다.")
    facts = lake.read(FACT, [day])
    if source.rows_written == 0 and facts.isEmpty():
        # 성공한 무검색일과 파일 유실을 구분하고 기존 결과가 있으면 보존한다.
        start, end = (at.replace(tzinfo=None) for at in bounds(day))
        with engine.connect() as db:
            existed = db.scalar(
                text(
                    f"SELECT 1 FROM tmi_admin.search_quality_hourly WHERE {SPAN} LIMIT 1"
                ),
                {"start": start, "end": end},
            )
        checks = dict.fromkeys(("DQ-U09", "DQ-C09", "DQ-S14", "DQ-R07"), 0)
        if existed:
            save_checks(engine, day, {"DQ-C09": 1})
            raise SystemExit(f"{day} 기존 검색 집계와 빈 Gold가 일치하지 않습니다.")
        save_checks(engine, day, checks)
        return 0

    checks = {}
    try:
        rows = aggregate(facts, day, source.rows_written, checks)
    except SystemExit:
        if checks:
            save_checks(engine, day, checks)
        raise
    checks["DQ-C09"] = abs(sum(row["searches"] for row in rows) - source.rows_written)
    checks["DQ-S14"] = 0
    try:
        checks["DQ-R07"] = len(
            missing_in_db(
                engine, "tmi.search_keywords", (row["keyword_id"] for row in rows)
            )
        )
    except SQLAlchemyError:
        save_checks(engine, day, {"DQ-R07": None})
        raise SystemExit(f"{day} 검색어 참조를 검사할 수 없습니다.") from None
    if any(checks.values()):
        save_checks(engine, day, checks)
        raise SystemExit(f"{day} 검색 품질 건수 또는 검색어 참조가 일치하지 않습니다.")
    return save(engine, day, rows, utcnow(), checks)


def main() -> None:
    parser = ArgumentParser(description=__doc__)
    parser.add_argument(
        "--date", type=date.fromisoformat, help="이 한국 시간 날짜만 다시 집계"
    )
    args = parser.parse_args()
    last = yesterday()
    day = args.date or last
    if day > last:
        raise SystemExit("아직 끝나지 않은 날은 계산하지 않습니다.")
    engine = create_engine(os.environ["ANALYTICS_DATABASE_URL"])
    spark = session(f"tmi-search-quality-hourly {day}")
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
                targets(engine, day, scheduled=scheduled),
                lambda past: build(lake, engine, past),
            )
    finally:
        spark.stop()


if __name__ == "__main__":
    main()
