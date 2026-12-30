"""검색 탭의 KST 구간과 실제로 해당 구간을 계산한 작업만 확인한다."""

from datetime import UTC, datetime, timedelta

from sqlalchemy.exc import DBAPIError

from tmi_admin.core.errors import AppError
from tmi_admin.modules.analytics.repository import analytics

HOUR = timedelta(hours=1)
DAY = 24 * HOUR
KST = 9 * HOUR
# 품질 작업은 수동 실행이다. 잠정값의 다음 일 재계산까지 하루를 둔다.
SOURCES = {
    "volume": ("search_hourly", "usage_daily", timedelta(hours=5, minutes=40)),
    "quality": ("search_quality_hourly", "search_quality_hourly", DAY),
    "trend": ("trend_keywords_hourly", "trend_daily", timedelta(hours=4, minutes=50)),
}


def midnight(at):
    return (at + KST).replace(hour=0) - KST


def iso(at):
    return at.isoformat() + "Z" if at else None


def read(db, query, **params):
    try:
        return analytics(db, query, **params)
    except DBAPIError:
        return None


def status(name, rows, runs, beats, start, end, now):
    step = DAY if name == "trend" else HOUR
    first = midnight(start) if step == DAY else start
    values = {row["bucket_start"]: row for row in rows if first <= row["bucket_start"] < end}
    last = max(values, default=None)
    at = last + step if last is not None else None
    pending_days = {midnight(b) for b, row in values.items() if row["pending"]}
    final_days = {midnight(b) for b, row in values.items() if not row["pending"]}
    pending = bool(pending_days)
    complete = len(values) * step == end - first and first == start
    _, job, due = SOURCES[name]
    days = [
        midnight(start) + i * DAY for i in range((midnight(end - HOUR) - midnight(start)).days + 1)
    ]
    latest = {r["partition_dt"]: r for r in runs if r["job"] == job}
    attempts = [(d, latest.get((d + KST).date())) for d in days]
    successful = {
        d: r["ended_at"] for d, r in attempts if r and r["status"] == "success" and r["ended_at"]
    }
    # 검색량·트렌드 확정값은 각 날짜의 실행 기록으로 확인한다. 품질은 행에 계산 시각이 있다.
    missing_run = name != "quality" and not final_days.issubset(successful)
    computed = max(successful.values(), default=None)
    if name == "quality":
        computed = max((r["computed_at"] for r in values.values()), default=computed)
    lag = None
    delayed = False
    for d, run in attempts:
        deadline = d + DAY + due + timedelta(minutes=30)
        if run and run["status"] == "failed":
            delayed = True
        if now >= deadline and ((run and run["status"] != "success") or d in pending_days):
            delayed = True
            lag = max(lag or 0, int((now - deadline).total_seconds()))
    if name == "volume" and (pending or not values):
        # 실제로 지연된 일 배치와 분 단위 갱신 중 더 오래 지연된 쪽을 표시한다.
        beat = beats.get("usage_hourly")
        computed = beat["computed_at"] if beat else None
        if beat:
            lag = max(lag or 0, beat["lag_seconds"], int((now - computed).total_seconds()))
            delayed |= lag >= 300
    if missing_run:
        computed = None
        complete = False
        if not delayed:
            lag = None
    if lag is None and computed and not delayed:
        lag = 0
    if "local_console_demo" in beats:
        state = "demo"
    elif delayed:
        state = "delayed"
    elif not values or not computed:
        state = "missing"
    elif pending:
        state = "provisional"
    elif len(values) * step < end - first:
        state = "partial"
    else:
        state = "final"
    return dict(
        state=state,
        as_of=iso(at),
        computed_at=iso(computed),
        lag_seconds=lag,
        is_provisional=pending if values else None,
        complete=complete,
    )


def report(db, w, now=None):
    now = now or datetime.now(UTC).replace(tzinfo=None)
    span = w.end - w.start
    if span % HOUR:
        raise AppError(422, "INVALID_PERIOD", "검색 통계는 1시간 단위로 조회하세요.")
    end, prev = (d.replace(minute=0, second=0, microsecond=0) for d in (w.end, w.previous_end))
    first = midnight(prev - span)
    beats = read(
        db,
        """SELECT pipeline,computed_at,lag_seconds FROM tmi_admin.aggregation_freshness
                 WHERE pipeline IN ('usage_hourly','local_console_demo')""",
    )
    runs = read(
        db,
        """SELECT job,partition_dt,status,ended_at FROM tmi_admin.pipeline_runs
                 WHERE id IN (SELECT MAX(id) FROM tmi_admin.pipeline_runs
                 WHERE job IN ('usage_daily','search_quality_hourly','trend_daily')
                 AND partition_dt BETWEEN :first AND :last GROUP BY job,partition_dt)""",
        first=(first + KST).date(),
        last=(end - HOUR + KST).date(),
    )
    jobs = {}
    for name, (table, _, _) in SOURCES.items():
        source = "AND source='search'" if name == "trend" else ""
        stamp = ",MAX(computed_at) AS computed_at" if name == "quality" else ""
        rows = read(
            db,
            f"""SELECT bucket_start,MAX(is_provisional) AS pending{stamp}
            FROM tmi_admin.{table} WHERE bucket_start>=:first AND bucket_start<:end
            {source} GROUP BY bucket_start""",
            first=first,
            end=end,
        )
        if rows is None or runs is None or beats is None:
            jobs[name] = dict(
                state="error",
                as_of=None,
                computed_at=None,
                lag_seconds=None,
                complete=False,
                is_provisional=None,
                comparable=False,
                previous_state="error",
            )
            continue
        current, previous = [
            status(name, rows, runs, {r["pipeline"]: r for r in beats}, at - span, at, now)
            for at in (end, prev)
        ]
        current["previous_state"] = previous["state"]
        current["comparable"] = all(
            s["state"] == "final" and s["complete"] for s in (current, previous)
        )
        jobs[name] = current
    return {
        "start": iso(end - span),
        "end": iso(end),
        "previous_start": iso(prev - span),
        "previous_end": iso(prev),
        "jobs": jobs,
    }
