"""작업별 마지막 시도와 품질 검사. 재실행 실패를 이전 성공으로 가리지 않는다."""

from datetime import date, timedelta

from sqlalchemy.exc import SQLAlchemyError

from tmi_admin.modules.analytics.repository import analytics

JOBS = ("ad_performance", "ad_mart")
CHECKS = ("DQ-S05", "DQ-S06", "DQ-S09", "DQ-U05")


def history(db, first: date, last: date) -> dict:
    try:
        runs = analytics(
            db,
            """
            SELECT job, partition_dt, status, started_at, ended_at, is_backfill
            FROM tmi_admin.pipeline_runs
            WHERE job IN ('ad_performance','ad_mart') AND partition_dt BETWEEN :first AND :last
            ORDER BY id DESC""",
            first=first,
            last=last,
        )
    except SQLAlchemyError:
        db.rollback()
        return {"state": "unavailable", "jobs": [], "checks": None}
    days = [str(last - timedelta(days=i)) for i in range((last - first).days + 1)]
    jobs = []
    for job in JOBS:
        latest = {}
        for run in runs:
            if run["job"] == job:
                latest.setdefault(str(run["partition_dt"]), run)
        status = [
            dict(latest[day]) if day in latest else {"partition_dt": day, "status": "missing"}
            for day in days
        ]
        jobs.append({"job": job, "days": status})
    try:
        checks = analytics(
            db,
            """
            SELECT check_id, status, observed, run_at FROM tmi_admin.dq_check_runs
            WHERE check_id IN ('DQ-S05','DQ-S06','DQ-S09','DQ-U05') AND partition_dt=:last
            ORDER BY id DESC""",
            last=last,
        )
    except SQLAlchemyError:
        db.rollback()
        checked = None
    else:
        checked = [
            next(
                (dict(c) for c in checks if c["check_id"] == key),
                {"check_id": key, "status": "missing"},
            )
            for key in CHECKS
        ]
    return {"state": "ok", "jobs": jobs, "checks": checked, "through": last}
