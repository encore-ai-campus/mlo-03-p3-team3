"""회원 일별 팩트와 28일 관찰·14일 결과 자료를 생성하는 Spark 배치."""

import json
import os
from datetime import UTC, timedelta

FACT = "mart/fact_member_day"
MEMBERS = "clean/members_db"

# 관측이 부족할 때 휴면과 하락을 단정하지 않는다. 동률은 같은 순위다.
SEGMENTS = """
WITH ratios AS (
 SELECT *,
   CASE WHEN active_day_count_28d > active_day_count_7d THEN
     CAST(3.0 * active_day_count_7d / (active_day_count_28d - active_day_count_7d)
          AS DECIMAL(7,4)) END AS activity_change_ratio,
   rank() OVER (ORDER BY active_day_count_28d DESC) AS position_no,
   count(*) OVER () AS population
 FROM daily_counts
)
SELECT user_id,
 CASE WHEN days_since_joined < 7 THEN 'new'
      WHEN NOT complete THEN 'regular'
      WHEN active_day_count_28d = 0 THEN 'dormant'
      WHEN 7 * active_day_count_7d < active_day_count_28d THEN 'cooling'
      WHEN (position_no - 1) * 10 < population THEN 'heavy'
      ELSE 'regular' END AS segment,
 activity_change_ratio
FROM ratios
"""

TRAINING = """
SELECT user_id, :cutoff AS reference_date,
 max(CASE WHEN dt = :cutoff THEN active_day_count_28d END) AS active_day_count_28d,
 max(CASE WHEN dt = :cutoff THEN activity_change_ratio END) AS activity_change_ratio,
 max(CASE WHEN dt = :cutoff THEN days_since_joined END) AS days_since_joined,
 sum(CASE WHEN dt <= :cutoff THEN received_like_count ELSE 0 END) AS received_like_count,
 sum(CASE WHEN dt <= :cutoff THEN received_comment_count ELSE 0 END) AS received_comment_count,
 sum(CASE WHEN dt <= :cutoff THEN received_follow_count ELSE 0 END) AS received_follow_count,
 sum(CASE WHEN dt <= :cutoff THEN follow_count ELSE 0 END) AS follow_count,
 1 - max(CASE WHEN dt > :cutoff AND is_active THEN 1 ELSE 0 END) AS label
FROM history
GROUP BY user_id
HAVING count(*) = 42 AND count(DISTINCT dt) = 42
 AND min(CASE WHEN is_virtual = false AND status = 'active' THEN 1 ELSE 0 END) = 1
"""

RECEIVED = """
WITH incoming AS (
 SELECT post_id, 'like' AS kind FROM reactions WHERE is_added AND reaction_type='like'
 UNION ALL
 SELECT post_id, 'comment' AS kind FROM comment_changes WHERE event_type='comment.created'
), recipients AS (
 SELECT author_id AS user_id, kind FROM incoming JOIN authors USING(post_id)
 UNION ALL
 SELECT target_user_id, 'follow' FROM relations WHERE is_added AND relation_type='follow'
)
SELECT user_id,
 count(CASE WHEN kind='like' THEN 1 END) AS received_like_count,
 count(CASE WHEN kind='comment' THEN 1 END) AS received_comment_count,
 count(CASE WHEN kind='follow' THEN 1 END) AS received_follow_count
FROM recipients GROUP BY user_id
"""


def window(day, size):
    return [day - timedelta(days=i) for i in reversed(range(size))]


def snapshot(lake, engine, day):
    from daily import bounds
    from sqlalchemy import text

    spark = lake.spark
    if not lake.has("raw/members_db", day):
        query = text(
            "SELECT id, role, status, created_at FROM tmi.users WHERE created_at < :end"
        )
        with engine.connect() as db:
            rows = [
                (*r[:3], r[3].replace(tzinfo=UTC))
                for r in db.execute(query, {"end": bounds(day)[1]})
            ]
        if not rows:
            raise ValueError("회원 사본이 비었습니다")
        raw = spark.createDataFrame(
            rows, "user_id long, role string, status string, created_at timestamp"
        )
        lake.write(raw, "raw/members_db", day)
    raw = lake.read("raw/members_db", [day])
    virtual = (
        spark.read.parquet(os.environ["VIRTUAL_MEMBERS_PATH"])
        .select("user_id")
        .distinct()
    )
    virtual = virtual.selectExpr("user_id", "true AS simulated_member")
    members = (
        raw.where("role='member'")
        .join(virtual, "user_id", "left")
        .selectExpr(
            "user_id",
            "status",
            "to_date(from_utc_timestamp(created_at,'Asia/Seoul')) AS joined_date",
            "coalesce(simulated_member,false) AS is_virtual",
        )
    )
    lake.write(members, MEMBERS, day)
    with engine.connect() as db:
        posts = [
            tuple(r) for r in db.execute(text("SELECT id, author_id FROM tmi.posts"))
        ]
    spark.createDataFrame(
        posts, "post_id long, author_id long"
    ).createOrReplaceTempView("authors")


def build(lake, day, first):
    from pyspark.sql import functions as F

    spark = lake.spark
    days = [d for d in window(day, 28) if d >= first]
    root = os.environ["MEMBER_DAYS_DIR"].rstrip("/")
    from members_daily import Store

    if any(not Store(spark, root).has(d) for d in days):
        raise ValueError("DAU 파티션 누락")
    paths = [f"{root}/dt={d}" for d in days]
    active = spark.read.option("basePath", root).parquet(*paths).distinct()
    active.groupBy("user_id").agg(
        F.countDistinct("dt").cast("int").alias("active_day_count_28d"),
        F.countDistinct(F.when(F.col("dt") >= day - timedelta(days=6), F.col("dt")))
        .cast("int")
        .alias("active_day_count_7d"),
        F.datediff(F.lit(day), F.max("dt")).alias("days_since_active"),
    ).createOrReplaceTempView("activity")
    for name in ("reactions", "comment_changes", "relations"):
        lake.read(f"clean/{name}", [day]).createOrReplaceTempView(name)
    spark.sql(RECEIVED).createOrReplaceTempView("received")
    lake.read(MEMBERS, [day]).where("status <> 'withdrawn'").createOrReplaceTempView(
        "members"
    )
    lake.read("mart/user_daily", [day]).createOrReplaceTempView("users_today")
    lake.read("mart/session", [day]).groupBy("user_id").count().createOrReplaceTempView(
        "visits"
    )
    previous = day - timedelta(days=1)
    if day > first:
        lake.read(FACT, [previous]).select(
            "user_id", "days_since_active"
        ).createOrReplaceTempView("prior")
    else:
        spark.sql(
            "SELECT user_id, CAST(NULL AS INT) AS days_since_active FROM members"
        ).createOrReplaceTempView("prior")
    counts = spark.sql(f"""
    SELECT user_id, joined_date, is_virtual, datediff(DATE '{day}',joined_date) AS days_since_joined,
      coalesce(a.days_since_active,p.days_since_active+1) AS days_since_active,
      coalesce(a.days_since_active=0,false) AS is_active,
      coalesce(active_day_count_7d,0) AS active_day_count_7d,
      coalesce(active_day_count_28d,0) AS active_day_count_28d,
      {len(days) == 28} AS complete,
      exposures AS exposure_count, views AS view_count, searches AS search_count,
      likes AS like_count, comments AS comment_count, posts AS post_count, follows AS follow_count,
      visits.count AS session_count, received_like_count, received_comment_count, received_follow_count
    FROM members LEFT JOIN activity a USING(user_id) LEFT JOIN prior p USING(user_id)
    LEFT JOIN users_today USING(user_id) LEFT JOIN visits USING(user_id) LEFT JOIN received USING(user_id)
    """)
    counts = counts.fillna(
        0, subset=[c for c in counts.columns if c.endswith("_count")]
    ).cache()
    counts.createOrReplaceTempView("daily_counts")
    fact = counts.drop("complete").join(spark.sql(SEGMENTS), "user_id")
    for kind in ("sent", "opened"):
        fact = fact.withColumn(f"{kind}_notification_count", F.lit(None).cast("long"))
    expected = spark.table("members").count()
    if (
        fact.count() != expected
        or fact.select("user_id").distinct().count() != expected
    ):
        raise ValueError("회원 수와 일별 팩트 불일치")
    lake.write(fact, FACT, day)
    counts.unpersist()


def training(lake, day, version):
    from pyspark.sql import functions as F

    days = window(day, 42)
    cutoff = days[27]
    for table, dates in [
        (FACT, days),
        (MEMBERS, days),
        ("clean/post_views", days[:28]),
    ]:
        if any(not lake.has(table, d) for d in dates):
            raise ValueError(f"{table} 기간 누락")
    history = lake.read(FACT, days).join(
        lake.read(MEMBERS, days).select("user_id", "dt", "status"), ["user_id", "dt"]
    )
    history.createOrReplaceTempView("history")
    features = lake.spark.sql(TRAINING, args={"cutoff": cutoff})
    views = (
        lake.read("clean/post_views", days[:28])
        .groupBy("user_id")
        .agg(F.countDistinct("post_id").alias("distinct_view_count"))
    )
    result = (
        features.join(views, "user_id", "left")
        .fillna(0, subset=["distinct_view_count"])
        .cache()
    )
    rows, rate = result.agg(F.count("*"), F.avg("label")).first()
    folder = lake.path("ai/churn_training") + f"/v={version}"
    card = {
        "start": str(days[0]),
        "reference_date": str(cutoff),
        "end": str(day),
        "rows": rows,
        "positive_rate": rate,
        "excluded": ["가상 회원", "42일 미충족", "탈퇴·정지 등 비활성 상태"],
    }
    result.write.mode("errorifexists").parquet(folder)
    out = lake.fs.create(lake.hadoop.Path(folder + "/_card.json"), False)
    try:
        out.write(bytearray(json.dumps(card, ensure_ascii=False), "utf-8"))
    finally:
        out.close()
        result.unpersist()


def main():
    from datetime import date

    from daily import yesterday
    from lake import Lake
    from pyspark.sql import SparkSession
    from sqlalchemy import create_engine

    day = yesterday()
    first = date.fromisoformat(os.environ["RETENTION_START"])
    if first > day:
        raise ValueError("시작일이 집계일보다 늦습니다")
    spark = (
        SparkSession.builder.appName("member-retention")
        .config("spark.sql.session.timeZone", "UTC")
        .getOrCreate()
    )
    try:
        lake = Lake(spark, os.environ["LAKE_DIR"])
        snapshot(lake, create_engine(os.environ["ANALYTICS_DATABASE_URL"]), day)
        build(lake, day, first)
        for table in ("raw/members_db", MEMBERS, FACT):
            lake.prune(table, day)
        if (day - first).days >= 41:
            training(lake, day, day + timedelta(days=1))
    finally:
        spark.stop()


if __name__ == "__main__":
    main()
