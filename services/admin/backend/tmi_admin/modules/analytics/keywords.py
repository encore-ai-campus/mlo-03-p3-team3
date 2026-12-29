from datetime import timedelta

from tmi_admin.core.errors import AppError
from tmi_admin.modules.analytics.repository import analytics


def rank(current, previous):
    prior = {row["id"]: int(row["volume"]) for row in previous}
    result = []
    for item in current:
        # 시간별 고유 인원을 더하면 같은 사람이 중복된다. 한 시간에 최소 5명인 경우만 공개한다.
        if item["peak"] < 5 or not item["volume"]:
            continue
        count = int(item["volume"])
        before = prior.get(item["id"], 0) if previous else None
        result.append(
            {
                "word": item["word"],
                "volume": count,
                "before": before,
                "rising": bool(before and before >= 10 and count - before >= 5),
                "growth": round(100 * (count - before) / before, 1) if before else None,
                "empty": int(item["empty"]),
                "clicks": int(item["clicks"]),
                "zero_rate": round(100 * int(item["empty"]) / count, 1),
            }
        )
    return result


def report(db, w, role):
    # 구버전 화면도 16:40~17:40을 보내면 종료 직전의 완료 구간인 16~17시를 본다.
    hour = timedelta(hours=1)
    span = w.end - w.start
    if span % hour:
        raise AppError(422, "INVALID_PERIOD", "검색 통계는 1시간 단위로 조회하세요.")
    end = w.end.replace(minute=0, second=0, microsecond=0)
    previous_end = w.previous_end.replace(minute=0, second=0, microsecond=0)

    def load(start, end):
        return analytics(
            db,
            """SELECT k.id,k.normalized AS word,SUM(s.searches) AS volume,
            MAX(s.unique_searchers) AS peak,SUM(s.zero_results) AS empty,SUM(s.clicks) AS clicks
            FROM tmi_admin.search_hourly s JOIN tmi.search_keywords k ON k.id=s.keyword_id
            WHERE k.review_status='approved' AND s.bucket_start>=:start AND s.bucket_start<:end
            GROUP BY k.id,k.normalized ORDER BY volume DESC,peak DESC,word ASC""",
            start=start,
            end=end,
        )

    current = load(end - span, end)
    if not current:
        return {"items": [], "available": False}

    # 시간별 행이 없는 경우 실제 무검색과 집계 누락을 구분할 수 없다.
    # 비교 기간이 일부만 채워졌을 때 신규나 급상승으로 잘못 분류하지 않는다.
    previous_start = previous_end - span
    coverage = analytics(
        db,
        """SELECT COUNT(DISTINCT bucket_start) AS bucket_count
        FROM tmi_admin.search_hourly
        WHERE bucket_start>=:start AND bucket_start<:end""",
        start=previous_start,
        end=previous_end,
    )
    complete = coverage and coverage[0]["bucket_count"] == span // hour
    items = rank(current, load(previous_start, previous_end) if complete else [])
    return {"items": items[:100], "available": True}
