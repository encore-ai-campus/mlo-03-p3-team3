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
    def load(start, end):
        return analytics(
            db,
            """SELECT k.id,k.normalized AS word,SUM(s.searches) AS volume,
            MAX(s.unique_searchers) AS peak,SUM(s.zero_results) AS empty,SUM(s.clicks) AS clicks
            FROM tmi_analytics.search_hourly s JOIN tmi.search_keywords k ON k.id=s.keyword_id
            WHERE k.review_status='approved' AND s.bucket_start>=:start AND s.bucket_start<:end
            GROUP BY k.id,k.normalized ORDER BY volume DESC,peak DESC,word ASC""",
            start=start,
            end=end,
        )

    current = load(w.start, w.end)
    items = rank(current, load(w.previous_start, w.previous_end))
    return {"items": items[:100], "available": bool(current)}
