import unicodedata
from datetime import timedelta

from sqlalchemy.exc import DBAPIError

from tmi_admin.core.errors import AppError
from tmi_admin.modules.analytics import search_ranking
from tmi_admin.modules.analytics.repository import analytics
from tmi_admin.modules.search.service import PRIVATE


def quality(item):
    """전체 시간의 분자·분모를 각각 더한다. 일부 시간만으로 비율을 내지 않는다."""
    if "covered" not in item or item["covered"] != item["buckets"]:
        return {
            "quality_state": "error" if "covered" not in item else "missing",
            "quality_searches": None,
            "quality_zero_results": None,
            "clicked_searches": None,
            "reacted_searches": None,
            "click_rate": None,
            "reaction_rate": None,
            # 구버전 화면과 CSV에 제공하던 값. 미집계 시 실제 클릭 수로 쓰지 않는다.
            "clicks": int(item["clicks"]),
            "zero_rate": round(100 * int(item["empty"]) / int(item["volume"]), 1),
        }
    searches = int(item["quality_searches"])
    empty = int(item["quality_zero_results"])
    clicked = int(item["clicked_searches"])
    reacted = int(item["reacted_searches"])
    results = searches - empty
    return {
        "quality_state": "provisional" if item["pending"] else "final",
        "quality_searches": searches,
        "quality_zero_results": empty,
        "clicks": int(item["actual_clicks"]),
        "clicked_searches": clicked,
        "reacted_searches": reacted,
        "zero_rate": round(100 * empty / searches, 1) if searches else None,
        "click_rate": round(100 * clicked / results, 1) if results else None,
        "reaction_rate": round(100 * reacted / clicked, 1) if clicked else None,
    }


def rank(current, previous):
    # 이전 기간의 인원도 독립적으로 확인한다. 소수 행을 버리면 0건으로 오인한다.
    prior = {row["id"]: int(row["volume"]) if row["peak"] >= 5 else None for row in previous}
    result = []
    for item in current:
        # 시간별 고유 인원을 더하면 같은 사람이 중복된다. 한 시간에 최소 5명인 경우만 공개한다.
        if item["peak"] < 5 or not item["volume"]:
            continue
        if PRIVATE.search(unicodedata.normalize("NFKC", item["word"])):
            continue
        count = int(item["volume"])
        before = prior.get(item["id"], 0) if previous else None
        if not previous:
            comparison = "missing"
        elif before is None:
            comparison = "protected"
        elif not before:
            comparison = "new"
        else:
            comparison = "available" if before >= 10 else "insufficient"
        result.append(
            {
                "word": item["word"],
                "volume": count,
                "before": before,
                "comparison_state": comparison,
                "rising": bool(before and before >= 10 and count - before >= 5),
                "growth": round(100 * (count - before) / before, 1)
                if comparison == "available"
                else None,
                "empty": int(item["empty"]),
                **quality(item),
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

    def load(start, end, *, with_quality=False):
        # #450의 기본 키가 시간·검색어 한 쌍이라 기존 순위의 건수를 늘리지 않는다.
        fields = join = ""
        if with_quality:
            fields = """, COUNT(*) AS buckets, COUNT(q.keyword_id) AS covered,
            SUM(q.searches) AS quality_searches, SUM(q.zero_results) AS quality_zero_results,
            SUM(q.clicks) AS actual_clicks, SUM(q.clicked_searches) AS clicked_searches,
            SUM(q.reacted_searches) AS reacted_searches, MAX(q.is_provisional) AS pending"""
            join = """LEFT JOIN tmi_admin.search_quality_hourly q
            ON q.bucket_start=s.bucket_start AND q.keyword_id=s.keyword_id"""
        return analytics(
            db,
            f"""SELECT k.id,k.normalized AS word,SUM(s.searches) AS volume,
            MAX(s.unique_searchers) AS peak,SUM(s.zero_results) AS empty,SUM(s.clicks) AS clicks
            {fields}
            FROM tmi_admin.search_hourly s JOIN tmi.search_keywords k ON k.id=s.keyword_id
            {join}
            WHERE k.review_status='approved' AND s.bucket_start>=:start AND s.bucket_start<:end
            GROUP BY k.id,k.normalized ORDER BY volume DESC,peak DESC,word ASC""",
            start=start,
            end=end,
        )

    try:
        current = load(end - span, end, with_quality=True)
    except DBAPIError:
        # 새 표가 아직 없거나 읽을 수 없는 환경에서도 순위 조회를 유지한다.
        # 기존 집계 자체의 오류는 그대로 상위 오류 처리기에 전달한다.
        current = load(end - span, end)
    fallback, windows = search_ranking.windows(db, w)
    if windows is None and not current:
        return {"items": [], "available": False}

    # 시간별 행이 없는 경우 실제 무검색과 집계 누락을 구분할 수 없다.
    # 비교 기간이 일부만 채워졌을 때 신규나 급상승으로 잘못 분류하지 않는다.
    previous_start = previous_end - span
    coverage = analytics(
        db,
        """SELECT
        COUNT(DISTINCT CASE WHEN bucket_start>=:prior AND bucket_start<:prior_end
          THEN bucket_start END) AS bucket_count,
        COUNT(DISTINCT CASE WHEN bucket_start>=:start AND bucket_start<:end
          THEN bucket_start END) AS current_count
        FROM tmi_admin.search_hourly
        WHERE (bucket_start>=:prior AND bucket_start<:prior_end)
           OR (bucket_start>=:start AND bucket_start<:end)""",
        prior=previous_start,
        prior_end=previous_end,
        start=end - span,
        end=end,
    )
    complete = coverage and coverage[0]["bucket_count"] == span // hour
    items = rank(
        current, load(previous_start, previous_end) if complete and windows is None else []
    )
    # 일부 시간에만 자료가 있으면 표시 가능한 행도 조회 기간 전체의 확정치가 아니다.
    if not coverage or coverage[0]["current_count"] != span // hour:
        for item in items:
            if item["quality_state"] == "final":
                item["quality_state"] = "partial"
    if windows is not None:
        return search_ranking.report(windows, {item["word"]: item for item in items})
    return {"items": items[:100], "available": True, "ranking_state": fallback}
