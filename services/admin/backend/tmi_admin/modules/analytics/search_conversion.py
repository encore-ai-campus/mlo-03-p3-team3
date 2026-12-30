"""관리자 검색 전환. 최초 검색 탭별로 합산한 숫자만 조회한다."""

from datetime import timedelta

from tmi_admin.core.errors import AppError
from tmi_admin.modules.analytics.repository import analytics
from tmi_admin.modules.analytics.service import KST

HOUR = timedelta(hours=1)
STAGES = ("searches", "results", "posts", "views", "reactions")
LATENCY = ("ms_under_100", "ms_100_299", "ms_300_499", "ms_500_plus", "ms_unknown")
METRICS = {*STAGES, *LATENCY, "members", "clicked"}

# 새 Gold가 실패하거나 전환 집계만 실패한 경우 옛 단계 수를 최신으로 표시하지 않는다.
# 이름은 위 고정 목록에서만 가져온다. 화면의 기간과 탭은 바인딩한다.
METRIC_NAMES = ", ".join(f"'search_flow_{name}'" for name in sorted(METRICS))
TOTALS = f"""
WITH latest AS (
    SELECT partition_dt, MAX(CASE WHEN job='search_daily' THEN id END) AS gold_id,
           MAX(CASE WHEN job='search_conversion_hourly' THEN id END) AS flow_id
    FROM tmi_admin.pipeline_runs
    WHERE partition_dt BETWEEN :first AND :last
      AND job IN ('search_daily','search_conversion_hourly')
    GROUP BY partition_dt
), checked AS (
    SELECT partition_dt, MIN(run_at) AS checked_at FROM tmi_admin.dq_check_runs
    WHERE status='pass' AND id IN (
        SELECT MAX(id) FROM tmi_admin.dq_check_runs
        WHERE partition_dt BETWEEN :first AND :last AND check_id IN ('DQ-U08','DQ-C08')
        GROUP BY partition_dt, check_id
    )
    GROUP BY partition_dt HAVING COUNT(*)=2
), ready AS (
    SELECT l.partition_dt FROM latest l
    JOIN tmi_admin.pipeline_runs g ON g.id=l.gold_id AND g.status='success'
    JOIN tmi_admin.pipeline_runs c ON c.id=l.flow_id AND c.status='success'
    JOIN checked q ON q.partition_dt=l.partition_dt AND q.checked_at>=g.started_at
    WHERE l.flow_id>l.gold_id AND c.rows_written=:expected
), hourly AS (
    SELECT a.metric, a.value, a.is_provisional,
           COUNT(*) OVER (PARTITION BY a.bucket_start) AS metric_count,
           MAX(CASE WHEN a.metric='search_flow_searches' THEN a.value END)
               OVER (PARTITION BY a.bucket_start) AS searches
    FROM tmi_admin.activity_hourly a
    JOIN ready r ON r.partition_dt=DATE(a.bucket_start + INTERVAL 9 HOUR)
    WHERE a.bucket_start>=:start AND a.bucket_start<:end AND a.dimension=:dimension
      AND a.metric IN ({METRIC_NAMES})
)
SELECT metric, SUM(value) AS total, MIN(CASE WHEN searches>0 THEN value END) AS minimum,
       COUNT(*) AS hours, MAX(is_provisional) AS pending
FROM hourly
WHERE metric_count={len(METRICS)}
GROUP BY metric
"""


def summarize(rows, hours):
    totals = {row["metric"].removeprefix("search_flow_"): row for row in rows}
    if set(totals) != METRICS or len({row["hours"] for row in rows}) != 1:
        return {"state": "missing", "hours": 0}
    covered = rows[0]["hours"]
    n = {key: int(row["total"]) for key, row in totals.items()}
    # 기간 차이로 소수 구간의 행동을 알아낼 수 없게 검색이 있던 모든 시간을 확인한다.
    if n["searches"] and (totals["members"]["minimum"] or 0) < 5:
        return {"state": "protected", "hours": covered}
    pending = any(row["pending"] for row in rows)
    state = "partial" if covered != hours else "provisional" if pending else "final"
    unknown = n["posts"] - n["views"]

    def rate(part, whole):
        return round(100 * part / whole, 1) if whole and not pending else None

    steps = []
    previous = None
    for key in STAGES:
        count = n[key]
        # 누락된 상세 열람은 이탈 증거가 아니다. 반응률의 분모는 확인된 열람이다.
        unmeasured = unknown > 0 and (key == "views" or (key == "reactions" and not previous))
        steps.append(
            {
                "stage": key,
                "count": None if unmeasured and count == 0 else count,
                "rate": None if unmeasured else rate(count, previous),
                "lost": previous - count if previous and not unmeasured and not pending else None,
            }
        )
        previous = count
    return {
        "state": state,
        "hours": covered,
        "pending": pending,
        "stages": steps,
        "unmeasured": unknown,
        "clicked": n["clicked"],
        "click_rate": rate(n["clicked"], n["results"]),
        "latency": {key: n[key] for key in LATENCY},
    }


def report(db, window, scope):
    span = window.end - window.start
    if span % HOUR:
        raise AppError(422, "INVALID_PERIOD", "검색 통계는 1시간 단위로 조회하세요.")
    hours = span // HOUR

    def read(until):
        end = until.replace(minute=0, second=0, microsecond=0)
        rows = analytics(
            db,
            TOTALS,
            start=end - span,
            end=end,
            dimension=f"search_{scope}",
            first=(end - span + KST).date(),
            last=(end + KST - timedelta(seconds=1)).date(),
            expected=24 * 4 * len(METRICS),
        )
        return summarize(rows, hours) | {
            "start": (end - span).isoformat() + "Z",
            "end": end.isoformat() + "Z",
        }

    return {
        "scope": scope,
        "hours": hours,
        "current": read(window.end),
        "previous": read(window.previous_end),
    }
