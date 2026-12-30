"""회원 일별 팩트와 28일 관찰·14일 결과 자료를 생성하는 Spark 배치."""

import json
import os
from argparse import ArgumentParser
from datetime import UTC, date, timedelta

FACT = "mart/fact_member_day"
RAW_MEMBERS = "raw/db_users"
MEMBERS = "clean/users"
VIRTUAL_MEMBERS = "clean/virtual_members"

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

def window(day, size):
    return [day - timedelta(days=i) for i in reversed(range(size))]


def virtual_members(lake, day):
    """그날의 가상 회원 명단. 없거나 늦으면 None이다(is_virtual은 참고 열이라 멈추지 않는다)."""
    path = os.environ.get("VIRTUAL_MEMBERS_PATH", lake.path(VIRTUAL_MEMBERS))
    if lake.hadoop.Path(path).equals(lake.hadoop.Path(lake.path(VIRTUAL_MEMBERS))):
        if lake.has(VIRTUAL_MEMBERS, day):
            return lake.read(VIRTUAL_MEMBERS, [day])
    elif lake.fs.exists(lake.hadoop.Path(path)):
        return lake.spark.read.parquet(path)
    print(f"{VIRTUAL_MEMBERS} {day} 명단이 없어 is_virtual을 NULL로 씁니다.")
    return None


# MariaDB의 열 권한 없음(ER_COLUMNACCESS_DENIED_ERROR)
COLUMN_DENIED = 1143


def fetch(engine, end):
    """tmi.users를 한 번 읽는다. suspended_until 권한이 아직 없으면 그 열 없이 읽는다."""
    from sqlalchemy import text
    from sqlalchemy.exc import DBAPIError

    def utc(value):
        return value and value.replace(tzinfo=UTC)

    def rows(columns):
        query = text(f"SELECT {', '.join(columns)} FROM tmi.users WHERE created_at < :end")
        with engine.connect() as db:
            found = db.execute(query, {"end": end})
            return columns, [(*row[:3], *map(utc, row[3:])) for row in found]

    columns = ["id", "role", "status", "created_at"]
    try:
        return rows([*columns, "suspended_until"])
    except DBAPIError as error:
        if not error.orig.args or error.orig.args[0] != COLUMN_DENIED:
            raise
    print("suspended_until 권한이 없어 그 열 없이 사본을 만듭니다. is_suspended는 NULL입니다.")
    return rows(columns)


def snapshot(lake, engine, day, *, allow_live=True):
    from daily import bounds

    if lake.has(MEMBERS, day):
        return
    spark = lake.spark
    if not lake.has(RAW_MEMBERS, day):
        if not allow_live:
            raise ValueError(f"{RAW_MEMBERS} {day} 이력 사본 누락")
        columns, rows = fetch(engine, bounds(day)[1].replace(tzinfo=None))
        if not rows:
            raise ValueError("회원 사본이 비었습니다")
        types = {"id": "BIGINT", "role": "STRING", "status": "STRING"}
        raw = spark.createDataFrame(
            rows, ", ".join(f"{name} {types.get(name, 'TIMESTAMP')}" for name in columns)
        )
        lake.write(raw, RAW_MEMBERS, day)
    raw = lake.read(RAW_MEMBERS, [day])
    if "id" in raw.columns:
        raw = raw.withColumnRenamed("id", "user_id")
    members = raw.where("role='member'")
    if (virtual := virtual_members(lake, day)) is not None:
        virtual = virtual.select("user_id").distinct()
        members = members.join(virtual.selectExpr("user_id", "true AS listed"), "user_id", "left")
        flag = "coalesce(listed,false) AS is_virtual"
    else:
        flag = "CAST(NULL AS BOOLEAN) AS is_virtual"
    # 옛 사본이나 권한 전 사본에 이 열이 없으면 그대로 둔다. NULL은 무기한 정지라 채우지 않는다.
    suspension = ["suspended_until"] if "suspended_until" in raw.columns else []
    members = members.selectExpr(
        "user_id",
        "status",
        "to_date(from_utc_timestamp(created_at,'Asia/Seoul')) AS joined_date",
        flag,
        *suspension,
    )
    lake.write(members, MEMBERS, day)


def build(lake, day, first):
    from mart import received
    from members_daily import Store
    from pyspark.sql import functions as F

    spark = lake.spark
    if not lake.has("clean/posts", day):
        raise ValueError(f"clean/posts {day} 완료 사본 누락")
    days = [d for d in window(day, 28) if d >= first]
    root = os.environ["MEMBER_DAYS_DIR"].rstrip("/")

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
    posts = lake.read("clean/posts", [day])
    received(lake, [day], posts).drop("dt").createOrReplaceTempView("received")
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
      visits.count AS session_count, received_like_count, received_bookmark_count,
      received_comment_count, received_follow_count
    FROM members LEFT JOIN activity a USING(user_id) LEFT JOIN prior p USING(user_id)
    LEFT JOIN users_today USING(user_id) LEFT JOIN visits USING(user_id) LEFT JOIN received USING(user_id)
    """)
    counts = counts.fillna(
        0, subset=[c for c in counts.columns if c.endswith("_count")]
    ).cache()
    counts.createOrReplaceTempView("daily_counts")
    try:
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
    finally:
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
    from daily import yesterday
    from lake import Lake
    from pyspark.sql import SparkSession
    from sqlalchemy import create_engine

    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--date", type=date.fromisoformat, help="저장된 사본으로 다시 계산할 날짜")
    parser.add_argument("--snapshot-only", action="store_true", help="회원 사본만 생성")
    args = parser.parse_args()
    latest = yesterday()
    day = args.date or latest
    if day > latest:
        raise ValueError("마감되지 않은 날입니다")
    spark = (
        SparkSession.builder.appName(f"tmi-member-retention {day}")
        .config("spark.sql.session.timeZone", "UTC")
        .getOrCreate()
    )
    try:
        lake = Lake(spark, os.environ["LAKE_DIR"])
        snapshot(
            lake,
            create_engine(os.environ["ANALYTICS_DATABASE_URL"]),
            day,
            allow_live=day == latest,
        )
        if args.snapshot_only:
            return
        # 배포 후 첫 실행이 만드는 날. 그 전의 회원 상태는 되살릴 수 없어 소급하지 않는다.
        if not os.environ.get("RETENTION_START"):
            raise SystemExit("회원 사본만 만들었습니다. spark.env에 RETENTION_START를 적으세요.")
        first = date.fromisoformat(os.environ["RETENTION_START"])
        if first > day:
            raise ValueError("시작일이 집계일보다 늦습니다")
        build(lake, day, first)
        # 날짜 지정 재계산은 저장된 다른 날짜와 학습 버전을 건드리지 않는다.
        if args.date is None:
            for table in (RAW_MEMBERS, MEMBERS, FACT):
                lake.prune(table, day)
            if (day - first).days >= 41:
                training(lake, day, day + timedelta(days=1))
    finally:
        spark.stop()


if __name__ == "__main__":
    main()
