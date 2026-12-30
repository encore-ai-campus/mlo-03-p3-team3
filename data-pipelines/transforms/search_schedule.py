"""공용 배치 잠금을 얻은 뒤 검색 예약의 중복 실행과 선행 작업 상태를 검사한다."""

import os
import sys
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.exc import SQLAlchemyError

HOURLY_JOBS = {"rank_recent": "search_rank_hourly_recent", "hourly_tags": "content_tag_hourly"}
DAILY_JOBS = {
    "search_daily",
    "search_quality_hourly",
    "search_rank_hourly",
    "search_reformulations_daily",
    "keyword_gap_daily",
}
FIRST_DAY = date(2026, 12, 30)
DAY = timedelta(days=1)
HOURLY_RUN = text(
    "SELECT 1 FROM tmi_admin.pipeline_runs "
    "WHERE job=:job AND is_backfill=0 AND started_at>=:start AND started_at<:end LIMIT 1"
)
LATEST = text(
    "SELECT status FROM tmi_admin.pipeline_runs "
    "WHERE partition_dt=:d AND job=:job ORDER BY id DESC LIMIT 1"
)


def utc_hour() -> datetime:
    # pipeline_runs.started_at은 시간대 표시가 없는 UTC DATETIME이다.
    return datetime.now(UTC).replace(tzinfo=None, minute=0, second=0, microsecond=0)


def hourly_blocked(db: Connection, job: str, start: datetime) -> str | None:
    # 처리 대상 시간이 전날일 수 있으므로 실행 시각을 기준으로 검사한다.
    params = {
        "job": HOURLY_JOBS[job],
        "start": start.isoformat(" "),
        "end": (start + timedelta(hours=1)).isoformat(" "),
    }
    if db.execute(HOURLY_RUN, params).first() is not None:
        return "이번 시간에 이미 정기 실행 이력이 있습니다."
    return None


def yesterday() -> date:
    return datetime.now(ZoneInfo("Asia/Seoul")).date() - DAY


def scheduled_date(requested: date | None, last: date) -> bool:
    """run_batch.sh가 예약에만 날짜와 IS_BACKFILL=0을 함께 전달한다."""
    return requested == last and last >= FIRST_DAY and os.environ.get("IS_BACKFILL") == "0"


def successful_updates(engine: Engine, job: str, changed: list[date]) -> list[date]:
    """예약에서는 입력이 바뀐 성공분만 갱신한다. 미실행·실패 복구는 수동으로 한다."""
    days = [day for day in changed if day >= FIRST_DAY]
    if not days:
        return []
    source = "lake_daily" if job == "search_daily" else "search_daily"
    query = text(
        "SELECT job, partition_dt FROM tmi_admin.pipeline_runs WHERE status='success' AND id IN ("
        "SELECT MAX(id) FROM tmi_admin.pipeline_runs WHERE job IN (:job, :source) "
        "AND partition_dt BETWEEN :start AND :end GROUP BY job, partition_dt)"
    )
    bounds = {"start": min(days) - DAY, "end": max(days) + DAY}
    with engine.connect() as db:
        rows = db.execute(query, {"job": job, "source": source, **bounds})
        done = {(name, date.fromisoformat(str(day))) for name, day in rows}
    # 검색별 Gold는 전날의 검색 시작과 다음 날의 클릭·반응까지 읽는다.
    offsets = (-DAY, timedelta(0), DAY) if source == "lake_daily" else (timedelta(0),)
    return [
        day
        for day in days
        if (job, day) in done and all((source, day + offset) in done for offset in offsets)
    ]


def daily_blocked(db: Connection, job: str, day: date) -> str | None:
    # 실패·실행 중·수동 재처리도 같은 날짜의 기존 실행으로 본다.
    if db.execute(LATEST, {"d": day.isoformat(), "job": job}).first() is not None:
        return "대상 날짜에 이미 실행 이력이 있습니다."

    if job == "search_daily":
        required = [("lake_daily", day - DAY), ("lake_daily", day)]
    else:
        required = [("search_daily", day)]
        if job == "keyword_gap_daily":
            required.append(("trend_daily", day))
    for source, partition in required:
        status = db.execute(
            LATEST, {"d": partition.isoformat(), "job": source}
        ).scalar_one_or_none()
        if status != "success":
            return f"{source} {partition}의 최신 실행 성공을 확인하지 못했습니다."
    return None


def main(args: list[str]) -> int:
    if len(args) == 2 and args[0] == "--hourly" and args[1] in HOURLY_JOBS:
        job = args[1]
        hour = utc_hour()
    elif len(args) == 2 and args[0] in DAILY_JOBS:
        job, target = args
        hour = None
        day = yesterday()
        if day < FIRST_DAY or target != day.isoformat():
            print("정기 집계가 허용된 한국 시간 어제 날짜만 실행할 수 있습니다.", file=sys.stderr)
            return 1
    else:
        print("검색 예약 이름과 실행 구분을 확인하세요.", file=sys.stderr)
        return 1
    try:
        engine = create_engine(os.environ["ANALYTICS_DATABASE_URL"], hide_parameters=True)
        try:
            with engine.connect() as db:
                db.exec_driver_sql("START TRANSACTION READ ONLY")
                if hour is None:
                    reason = daily_blocked(db, job, day)
                else:
                    reason = hourly_blocked(db, job, hour)
        finally:
            engine.dispose()
    except (SQLAlchemyError, KeyError, ValueError, ImportError, OSError):
        # 연결 예외에 접속 주소와 SQL이 포함될 수 있다.
        print("검색 예약 실행 이력을 조회하지 못했습니다.", file=sys.stderr)
        return 1
    if reason:
        print(reason, file=sys.stderr)
        return 1
    if (hour is None and day != yesterday()) or (hour is not None and hour != utc_hour()):
        print("실행 조건 확인 중 예약 대상 시간이 변경됐습니다.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
