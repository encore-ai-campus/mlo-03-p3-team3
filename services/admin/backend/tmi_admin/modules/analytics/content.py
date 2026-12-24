from tmi_admin.modules.analytics.buckets import series, totals
from tmi_admin.modules.analytics.repository import analytics
from tmi_admin.modules.posts.models import Comment, Post, PostLike
from tmi_admin.modules.social.models import Follow


def report(db, w, role):
    rows = analytics(
        db,
        """SELECT content_type,SUM(posts_created) AS posts,
        SUM(posts_deleted) AS deleted,SUM(comments_created) AS comments,
        SUM(likes_added) AS likes,SUM(views) AS views
        FROM tmi_analytics.content_hourly WHERE bucket_start>=:start AND bucket_start<:end
        GROUP BY content_type""",
        start=w.start,
        end=w.end,
    )
    return {
        **totals(db, w, {"posts": Post, "comments": Comment, "likes": PostLike, "follows": Follow}),
        "series": series(db, w, Post.created_at),
        "responses": series(db, w, Comment.created_at),
        "types": [dict(row) for row in rows],
    }
