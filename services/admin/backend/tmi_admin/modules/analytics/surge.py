"""지금 관심이 급증한 게시물 (#261). transforms/post_surge.py(Spark)가 1분마다 쓴 표를 읽는다."""

from datetime import timedelta

from tmi_admin.db.base import utcnow
from tmi_admin.modules.analytics.repository import analytics

RECENT = timedelta(hours=1)
# 이보다 오래 새 구간이 없으면 이용이 적거나 집계가 멈춘 것이다. 표만으로는 둘을 구분할 수 없다.
QUIET = timedelta(minutes=30)
LISTED = 10


def report(db):
    now = utcnow()
    newest = analytics(db, "SELECT MAX(window_end) AS latest FROM tmi_analytics.post_surge_5m")
    latest = newest[0]["latest"] if newest else None
    if latest is None:
        return {"state": "missing", "latest": None, "posts": []}
    # 글마다 마지막으로 급증한 구간 하나만 보여 준다.
    rows = analytics(
        db,
        """SELECT p.id,p.title,s.window_end,s.viewers,s.interested,s.usual
        FROM (SELECT post_id,MAX(window_end) AS window_end FROM tmi_analytics.post_surge_5m
        WHERE is_surge=1 AND window_end>:since GROUP BY post_id) t
        JOIN tmi_analytics.post_surge_5m s ON s.post_id=t.post_id AND s.window_end=t.window_end
        JOIN tmi.posts p ON p.id=s.post_id WHERE p.status='active'
        ORDER BY s.window_end DESC,s.interested/s.usual DESC,p.id LIMIT :listed""",
        since=now - RECENT,
        listed=LISTED,
    )
    return {
        "state": "ready" if now - latest < QUIET else "quiet",
        "latest": latest.isoformat() + "Z",
        "posts": [
            {
                "id": row["id"],
                "title": row["title"],
                "window_end": row["window_end"].isoformat() + "Z",
                "viewers": row["viewers"],
                "interested": row["interested"],
                "usual": float(row["usual"]),
            }
            for row in rows
        ],
    }
