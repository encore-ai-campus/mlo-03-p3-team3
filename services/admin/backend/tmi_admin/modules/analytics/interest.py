"""게시물 관심도 (#258). data-pipelines/transforms/post_dwell.py가 만든 하루 집계를 읽는다."""

from datetime import datetime, time, timedelta
from statistics import median

from tmi_admin.modules.analytics.repository import analytics
from tmi_admin.modules.analytics.service import KST

# 몇 번만 보인 글의 비율은 믿기 어렵다(체류 시간 집계와 같은 기준).
MIN_SAMPLES = 50
LISTED = 10


def percent(part, whole):
    return round(100 * int(part) / int(whole), 1) if whole >= MIN_SAMPLES else None


def middle_dwell(db, key, first, last, ids=None):
    """하루 중앙값들을 노출 수만큼 세어 다시 고른 중앙값. 여러 날의 원본은 남아 있지 않다."""
    names = {f"id{n}": value for n, value in enumerate(ids or [])}
    chosen = f"AND post_id IN ({','.join(':' + name for name in names)})" if names else ""
    rows = analytics(
        db,
        f"""SELECT k,MIN(ms) AS ms FROM (
        SELECT {key} AS k,dwell_p50_ms AS ms,
        SUM(exposures) OVER (PARTITION BY {key} ORDER BY dwell_p50_ms) AS seen,
        SUM(exposures) OVER (PARTITION BY {key}) AS total
        FROM tmi_analytics.post_dwell_daily
        WHERE stat_date BETWEEN :first AND :last AND dwell_p50_ms IS NOT NULL {chosen}
        ) t WHERE seen*2>=total GROUP BY k""",
        first=first,
        last=last,
        **names,
    )
    return {row["k"]: row["ms"] for row in rows}


def by_type(rows, dwell):
    return [
        {
            "content_type": row["content_type"],
            "exposures": int(row["exposures"]),
            "dwell_ms": dwell.get(row["content_type"]),
            "interest_rate": percent(row["interested"], row["exposures"]),
            "skip_rate": percent(row["skipped"], row["exposures"]),
            "completion_rate": percent(row["completed"], row["plays"]),
        }
        for row in rows
    ]


def pick(rows):
    """노출이 충분한 글에서 세 목록을 고른다."""
    items = [
        {
            "id": row["id"],
            "title": row["title"],
            "content_type": row["content_type"],
            "exposures": int(row["exposures"]),
            "interest_rate": percent(row["interested"], row["exposures"]),
            "skip_rate": percent(row["skipped"], row["exposures"]),
            "likes": row["likes"],
        }
        for row in rows
    ]
    if not items:
        return {"high": [], "quiet": [], "skipped": []}

    def top(key, chosen):
        found = [x for x in chosen if x[key]]
        return sorted(found, key=lambda x: (-x[key], -x["exposures"], x["id"]))[:LISTED]

    def liked(x):
        return x["likes"] / x["exposures"]

    usual_interest = median(x["interest_rate"] for x in items)
    usual_likes = median(map(liked, items))
    quiet = [x for x in items if x["interest_rate"] > usual_interest and liked(x) <= usual_likes]
    return {
        "high": top("interest_rate", items),
        "quiet": top("interest_rate", quiet),
        "skipped": top("skip_rate", items),
    }


def report(db, w, role):
    # 하루 단위 집계라 조회 기간에 걸친 한국 시간 날짜를 모두 넣는다.
    first = (w.start + KST).date()
    last = (w.end + KST - timedelta(microseconds=1)).date()
    days = {"first": first, "last": last}
    types = analytics(
        db,
        """SELECT content_type,SUM(exposures) AS exposures,
        SUM(grade_interest+grade_high) AS interested,SUM(grade_skip) AS skipped,
        SUM(video_plays) AS plays,SUM(video_completed) AS completed
        FROM tmi_analytics.post_dwell_daily WHERE stat_date BETWEEN :first AND :last
        GROUP BY content_type ORDER BY content_type""",
        **days,
    )
    posts = analytics(
        db,
        """SELECT t.*,(SELECT COUNT(*) FROM tmi.post_likes l WHERE l.post_id=t.id
        AND l.created_at>=:start AND l.created_at<:end) AS likes FROM (
        SELECT p.id,p.title,d.content_type,SUM(d.exposures) AS exposures,
        SUM(d.grade_interest+d.grade_high) AS interested,SUM(d.grade_skip) AS skipped
        FROM tmi_analytics.post_dwell_daily d JOIN tmi.posts p ON p.id=d.post_id
        WHERE d.stat_date BETWEEN :first AND :last AND p.status='active'
        GROUP BY p.id,p.title,d.content_type HAVING SUM(d.exposures)>=:enough) t""",
        **days,
        start=datetime.combine(first, time.min) - KST,
        end=datetime.combine(last, time.min) - KST + timedelta(days=1),
        enough=MIN_SAMPLES,
    )
    lists = pick(posts)
    ids = sorted({row["id"] for rows in lists.values() for row in rows})
    dwell = middle_dwell(db, "post_id", first, last, ids) if ids else {}
    for rows in lists.values():
        for row in rows:
            row["dwell_ms"] = dwell.get(row["id"])
    return {
        "from": first,
        "to": last,
        "types": by_type(types, middle_dwell(db, "content_type", first, last) if types else {}),
        "posts": lists,
    }
