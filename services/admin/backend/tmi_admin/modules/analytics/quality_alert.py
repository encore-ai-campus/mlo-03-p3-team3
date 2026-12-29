"""검색 순위와 품질에 관계된 검사만 한국 날짜별 최신 시도 기준으로 요약한다."""

from datetime import timedelta

from sqlalchemy.exc import DBAPIError

from tmi_admin.modules.analytics.repository import analytics

# DQ-U03, S08은 여러 서비스의 최대 오차를 합쳐 검색만의 문제인지 확정할 수 없다.
BOTH = ("volume", "quality")
RULES = {
    "DQ-R05": BOTH,
    "DQ-U08": ("quality",),
    "DQ-C08": ("quality",),
    "DQ-S13": BOTH,
    "DQ-R07": ("quality",),
    "DQ-U09": ("quality",),
    "DQ-C09": ("quality",),
    "DQ-S14": ("quality",),
}
KST = timedelta(hours=9)


def days(end, span):
    stop = end.replace(minute=0, second=0, microsecond=0) + KST
    first = (stop - span).date()
    last = (stop - timedelta(microseconds=1)).date()
    return {first + timedelta(days=i) for i in range((last - first).days + 1)}


def summary(db, window):
    span = window.end - window.start
    current = days(window.end, span)
    previous = days(window.previous_end, span)
    # 이전 기간은 검색량의 증가율·신규 판정에만 영향을 준다.
    expected = {
        (day, check)
        for day in current | previous
        for check, metrics in RULES.items()
        if day in current or "volume" in metrics
    }
    try:
        rows = analytics(
            db,
            """
            SELECT r.partition_dt,r.check_id,r.status,r.run_at,c.affects_metrics
            FROM tmi_admin.dq_check_runs r JOIN tmi_admin.dq_checks c ON r.check_id=c.check_id
            WHERE r.id IN (SELECT MAX(id) FROM tmi_admin.dq_check_runs
                WHERE partition_dt BETWEEN :start AND :end GROUP BY check_id,partition_dt)
            ORDER BY r.partition_dt, r.check_id""",
            start=min(previous),
            end=max(current),
        )
    except DBAPIError:
        return {"quality_checks": "error", "quality_warning": None}
    failed = []
    passed = set()
    unknown = False
    for row in rows:
        day, check = row["partition_dt"], row["check_id"]
        if (day, check) not in expected or "searches" not in row["affects_metrics"].split(","):
            continue
        if row["status"] == "pass":
            passed.add((day, check))
        elif row["status"] == "fail":
            metrics = list(RULES[check]) if day in current else []
            if day in previous and "volume" in RULES[check]:
                metrics.append("comparison")
            failed.append(
                {
                    "check_id": check,
                    "day": day.isoformat(),
                    "metrics": metrics,
                    "since": row["run_at"].isoformat() + "Z",
                }
            )
        else:
            unknown = True
    if failed:
        return {"quality_checks": "fail", "quality_warning": {**failed[0], "affected": failed}}
    state = (
        "error"
        if unknown
        else "pass"
        if passed == expected
        else "partial"
        if passed
        else "unchecked"
    )
    return {"quality_checks": state, "quality_warning": None}
