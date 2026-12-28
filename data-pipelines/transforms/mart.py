"""clean의 표를 회원·글·이용 단위로 묶어 분석 표(mart)를 만든다. lake_daily.py가 부른다."""

from datetime import date, timedelta
from functools import reduce

from daily import SIMULATED, bounds, utcnow
from lake import CLEAN, MART, Lake
from sqlalchemy import text
from sqlalchemy.engine import Engine

TABLES = ("user_daily", "post_daily", "session")
GAP_MINUTES = 30  # 기획서 4.5: 활동이 이만큼 끊기면 새 이용으로 센다.
FUNNEL_DAYS = 30
# 활동으로 세는 것: 이름 → (clean의 표, 조건, 회원 번호 열). 켠 것만 세고 끈 것은 세지 않는다.
ACTS = {
    "exposures": ("post_exposures", "true", "user_id"),
    "views": ("post_views", "true", "user_id"),
    "videos": ("video_watches", "true", "user_id"),
    "searches": ("searches", "true", "user_id"),
    "likes": ("reactions", "is_added AND reaction_type = 'like'", "user_id"),
    "bookmarks": ("reactions", "is_added AND reaction_type = 'bookmark'", "user_id"),
    "follows": ("relations", "is_added AND relation_type = 'follow'", "user_id"),
    "posts": ("post_changes", "event_type = 'post.created'", "author_id"),
    "comments": ("comment_changes", "event_type = 'comment.created'", "author_id"),
}
ON_POST = ("exposures", "views", "videos", "likes", "bookmarks", "comments")
FUNNEL = {  # 화면의 단계 순서. 앞 단계를 모두 한 회원만 다음 단계에 센다.
    "funnel_signup": "true",
    "funnel_view": "exposures + views > 0",
    "funnel_create": "follows + posts > 0",
    "funnel_react": "likes + bookmarks + comments > 0",
}

SAVE_FUNNEL = text(
    "REPLACE INTO tmi_admin.activity_hourly "
    "(bucket_start, metric, dimension, value, is_provisional, computed_at) "
    "VALUES (:bucket, :metric, 'all', :value, :provisional, :now)"
)
JOINED = text(
    "SELECT id FROM tmi.users WHERE role = 'member' AND created_at >= :start AND created_at < :end"
)


def acts(lake: Lake, days: list[date]):
    """활동 하나에 한 행: act, user_id, session_id, post_id, occurred_at, dt. 가상 이벤트는 뺀다."""
    parts = []
    for name, (table, condition, user) in ACTS.items():
        found = lake.read(f"{CLEAN}/{table}", days)
        session = "session_id" if "session_id" in found.columns else "CAST(NULL AS STRING)"
        post = "post_id" if name in ON_POST else "CAST(NULL AS BIGINT)"
        parts.append(
            found.where(condition)
            .selectExpr(
                f"'{name}' AS act",
                f"{user} AS user_id",
                f"{session} AS session_id",
                f"{post} AS post_id",
                "occurred_at",
                "dt",
            )
            .where(f"coalesce(session_id, '') NOT LIKE '{SIMULATED}%'")
        )
    return reduce(lambda left, right: left.unionByName(right), parts)


def counts(names) -> list:
    from pyspark.sql import functions as F

    return [F.count(F.when(F.col("act") == name, 1)).alias(name) for name in names]


def sessions(found, day: date):
    """같은 회원의 활동이 30분 이상 끊기면 새 이용이다. 비회원은 화면이 만든 번호로 나눈다."""
    from pyspark.sql import Window
    from pyspark.sql import functions as F

    guest = F.when(F.col("user_id").isNull(), F.col("session_id"))
    actor = found.withColumn("session_id", guest).where("user_id IS NOT NULL OR session_id != ''")
    order = Window.partitionBy("user_id", "session_id").orderBy("occurred_at")
    before = F.lag("occurred_at").over(order)
    fresh = before.isNull() | (
        F.col("occurred_at") >= before + F.expr(f"INTERVAL {GAP_MINUTES} MINUTES")
    )
    started = actor.withColumn("fresh", fresh.cast("int")).withColumn(
        "nth", F.sum("fresh").over(order.rowsBetween(Window.unboundedPreceding, 0))
    )
    return (
        started.groupBy("user_id", "session_id", "nth")
        .agg(
            F.min("occurred_at").alias("started_at"),
            F.max("occurred_at").alias("ended_at"),
            F.min("dt").alias("day"),
            F.count("*").alias("event_count"),
        )
        # 자정을 넘긴 이용은 시작한 날에 넣는다.
        .where(F.col("day") == F.lit(day))
        .drop("nth", "day")
    )


def build(spark, lake: Lake, day: date, absent: set[int]) -> dict[str, int]:
    """그날의 표 세 개를 통째로 바꾸고 행 수를 준다. absent는 DB에 없는 글이다."""
    from pyspark.sql import functions as F

    near = acts(lake, [day + timedelta(days=n) for n in (-1, 0, 1)]).cache()
    today = near.where(F.col("dt") == F.lit(day))
    users = (
        today.where("user_id IS NOT NULL")
        .groupBy("user_id")
        .agg(
            *counts(ACTS),
            F.min("occurred_at").alias("first_at"),
            F.max("occurred_at").alias("last_at"),
        )
    )
    gone = spark.createDataFrame([(post,) for post in absent], "post_id BIGINT")
    posts = (
        today.where("post_id IS NOT NULL")
        .join(F.broadcast(gone), "post_id", "left_anti")
        .groupBy("post_id")
        .agg(
            *counts(ON_POST),
            F.countDistinct(
                F.when(
                    F.col("act").isin("exposures", "views"),
                    F.coalesce(F.col("user_id").cast("string"), F.col("session_id")),
                )
            ).alias("viewers"),
        )
    )
    made = {}
    for name, frame in zip(TABLES, (users, posts, sessions(near, day)), strict=True):
        lake.write(frame, f"{MART}/{name}", day)
        made[name] = lake.read(f"{MART}/{name}", [day]).count()
    near.unpersist()
    return made


def steps(found, members: set[int]) -> dict[str, int]:
    """가입한 회원 가운데 단계마다 남은 사람 수."""
    from pyspark.sql import functions as F

    whole = found.groupBy("user_id").agg(*(F.sum(name).alias(name) for name in ACTS))
    marks = whole.selectExpr("user_id", *(f"{rule} AS {name}" for name, rule in FUNNEL.items()))
    left, result = set(members), {}
    rows = {row.user_id: row for row in marks.collect() if row.user_id in members}
    for name in FUNNEL:
        if name != "funnel_signup":
            left = {user for user in left if user in rows and rows[user][name]}
        result[name] = len(left)
    return result


def save_funnel(engine: Engine, lake: Lake, day: date) -> int:
    """최근 30일에 가입한 회원의 단계별 인원을 그날 23시(한국 시간) 자리에 쓴다."""
    days = [day - timedelta(days=back) for back in range(FUNNEL_DAYS)]
    start, end = (at.replace(tzinfo=None) for at in (bounds(days[-1])[0], bounds(day)[1]))
    with engine.connect() as db:
        members = set(db.scalars(JOINED, {"start": start, "end": end}))
    whole = all(lake.has(f"{MART}/user_daily", past) for past in days)
    result = steps(lake.read(f"{MART}/user_daily", days), members)
    bucket = end - timedelta(hours=1)
    rows = [
        {
            "bucket": bucket,
            "metric": name,
            "value": value,
            "provisional": not whole,
            "now": utcnow(),
        }
        for name, value in result.items()
    ]
    with engine.begin() as db:
        db.execute(SAVE_FUNNEL, rows)
    print(day, ", ".join(f"{name} {value:,}" for name, value in result.items()))
    return len(rows)
