"""글이 화면에 한 번 보인 것을 한 행으로 모으고, 회원별 28일 관심을 세는 Spark 배치다(요청서 1).

- mart/fact_feed_impression: 노출, 추천된 이유, 노출 뒤 30분 안의 반응.
- mart/user_interest_daily: 회원이 태그와 글쓴이마다 28일 동안 보인 관심.
- mart/dim_date, dim_post, dim_user: 지금 값만 둔다. 날짜로 나누지 않고 매일 통째로 바꾼다.
- 자정을 넘긴 반응이 있어 어제와 그제를 매일 다시 만든다. 그제 값부터 확정이다.
"""

import os
from argparse import ArgumentParser
from collections.abc import Iterator
from datetime import date, timedelta

from ad_mart import session
from daily import FAKE_IDS, SIMULATED, fake, recorded, show, utcnow, yesterday
from db_daily import HASHTAGS, MEDIA, POSTS
from lake import CLEAN, MART, Lake
from lake_daily import LATE_DAYS, days_between, save_checks
from member_retention import MEMBERS
from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from virtual_members import TABLE as VIRTUAL

JOB = "feed_daily"
REACT_MINUTES = 30  # 노출 뒤 이 안의 반응만 그 노출에 붙인다.
INTEREST_DAYS = 28
INTERESTED_MS = 5000
SKIPPED_MS = 500
# 노출 한 번에서 얻는 관심 점수. 5초 이상 보기, 좋아요, 더 큰 반응(북마크, 댓글, 팔로우)을 더하고
# 1점을 넘지 않는다. 비율은 우리가 정한 값이다. 인스타그램은 반응마다 무게가 다르다고만 밝혔다.
WATCHED_POINT, LIKE_POINT, STRONG_POINT = 0.25, 0.5, 1
SOURCE_TAG = "aihub한국어sns5000"  # 주제가 아니라 글을 가져온 곳을 적은 태그
EXPOSURES = f"{CLEAN}/post_exposures"
FACT = f"{MART}/fact_feed_impression"
INTEREST = f"{MART}/user_interest_daily"
DIM_DATE = f"{MART}/dim_date"
DIM_POST = f"{MART}/dim_post"
DIM_USER = f"{MART}/dim_user"

# 나중에 더한 열과 표. 그 전에 저장한 날에는 없으므로 비워서 읽는다.
ADDED = {
    "post_exposures": {"feed_request_id": "STRING", "exposed_at": "TIMESTAMP"},
    "post_views": {"from_impression_id": "STRING"},
    "reactions": {"impression_id": "STRING"},
    "comment_changes": {"impression_id": "STRING"},
}
NEW_TABLES = {
    "feed_served": "occurred_at TIMESTAMP, feed_request_id STRING, ranker_version STRING, "
    "post_id BIGINT, candidate_source STRING",
    "post_feedback": "event_id STRING, occurred_at TIMESTAMP, is_not_interested BOOLEAN, "
    "user_id BIGINT, post_id BIGINT, impression_id STRING",
}
SOURCES = (
    "post_exposures", "post_views", "reactions", "comment_changes", "relations",
    "video_watches", "post_changes", "feed_served", "post_feedback",
)

# 가장 새 사본의 글과, 사본을 뜬 뒤에 쓴 글.
POSTS_SQL = """
SELECT post_id, author_id, post_status, true AS is_copied FROM copied_posts
UNION ALL
SELECT c.post_id, min(c.author_id), 'active', false FROM post_changes c
LEFT ANTI JOIN copied_posts p ON p.post_id = c.post_id
GROUP BY c.post_id
"""
# 넣지 않을 이유(reason)를 붙인 노출. 넣을 행은 비어 있다.
SEEN_SQL = f"""
SELECT e.*, p.author_id, p.is_copied,
       coalesce(e.recorded_at, timestampadd(MILLISECOND, -e.visible_ms, e.occurred_at))
         AS exposed_at,
       coalesce(e.session_id, '') LIKE '{SIMULATED}%' OR v.user_id IS NOT NULL AS is_virtual,
       e.surface LIKE 'home%' AS is_feed,
       CASE WHEN {fake("e.session_id", "e.user_id")} OR coalesce(e.user_id, 0) >= {FAKE_IDS}
            THEN 'fake_member'
            WHEN p.post_id IS NULL THEN 'missing_post'
            WHEN p.post_status = 'ad' THEN 'ad_post' END AS reason
FROM exposures e
LEFT JOIN known_posts p ON p.post_id = e.post_id
LEFT JOIN virtual_members v ON v.user_id = e.user_id
"""
# 회원의 반응. item이 같은 것끼리 누르고 취소한 짝이다.
ACTS_SQL = """
SELECT event_id, reaction_type AS kind, string(post_id) AS item, occurred_at, event_seq,
       is_added, user_id, post_id, CAST(NULL AS BIGINT) AS author_id, impression_id
FROM reactions
UNION ALL
SELECT event_id, 'comment', string(comment_id), occurred_at, event_seq,
       event_type = 'comment.created', author_id, post_id, NULL, impression_id
FROM comment_changes WHERE event_type IN ('comment.created', 'comment.deleted')
UNION ALL
SELECT event_id, 'follow', string(target_user_id), occurred_at, event_seq,
       is_added, user_id, NULL, target_user_id, NULL
FROM relations WHERE relation_type = 'follow'
UNION ALL
SELECT event_id, 'detail', event_id, occurred_at, NULL, true, user_id, post_id, NULL,
       from_impression_id
FROM post_views WHERE user_id IS NOT NULL
UNION ALL
SELECT event_id, 'hide', string(post_id), occurred_at, NULL,
       is_not_interested, user_id, post_id, NULL, impression_id
FROM post_feedback
"""
# 반응 하나를 피드 노출 하나에 붙인다. 화면이 보낸 번호가 있으면 그 노출, 없으면 시간으로 정한다.
MATCHED_SQL = f"""
WITH opened AS (
  SELECT impression_id, max(from_impression_id) AS from_impression_id
  FROM post_views WHERE from_impression_id IS NOT NULL GROUP BY impression_id
), added AS (
  -- 상세에서 누른 반응에는 상세의 번호가 있다. 그 상세를 연 피드 노출로 바꾼다.
  SELECT a.*, coalesce(o.from_impression_id, a.impression_id) AS source
  FROM acts a LEFT JOIN opened o ON o.impression_id = a.impression_id WHERE a.is_added
)
SELECT * FROM (
  SELECT a.event_id, a.kind, a.item, a.user_id, e.impression_id, e.exposed_at,
         row_number() OVER (
           PARTITION BY a.event_id ORDER BY e.exposed_at DESC, e.impression_id DESC) AS turn
  FROM added a JOIN seen e ON e.user_id = a.user_id AND e.is_feed AND e.reason IS NULL
   AND CASE WHEN a.kind = 'follow' THEN e.author_id = a.author_id
            ELSE e.post_id = a.post_id END
   AND a.occurred_at < e.exposed_at + INTERVAL {REACT_MINUTES} MINUTES
   AND CASE WHEN a.source IS NULL THEN a.occurred_at >= e.exposed_at
            ELSE e.impression_id = a.source END
) WHERE turn = 1
"""
FACT_SQL = f"""
WITH kept AS (
  -- 30분 안에 취소했으면 하지 않은 것이다. 마지막 상태만 본다.
  SELECT m.impression_id, m.kind
  FROM matched m JOIN acts l ON l.user_id = m.user_id AND l.kind = m.kind AND l.item = m.item
   AND l.occurred_at < m.exposed_at + INTERVAL {REACT_MINUTES} MINUTES
  GROUP BY m.impression_id, m.kind, m.item
  HAVING max_by(l.is_added, struct(coalesce(l.event_seq, 0), l.occurred_at, l.event_id))
), did AS (
  SELECT impression_id, bool_or(kind = 'detail') AS opened, bool_or(kind = 'like') AS liked,
         bool_or(kind = 'bookmark') AS bookmarked, bool_or(kind = 'comment') AS commented,
         bool_or(kind = 'follow') AS followed, bool_or(kind = 'hide') AS hid
  FROM kept GROUP BY impression_id
), watched AS (
  SELECT impression_id, sum(covered_ms) / nullif(sum(duration_ms), 0) AS ratio
  FROM video_watches GROUP BY impression_id
), served AS (
  SELECT feed_request_id, post_id, min_by(candidate_source, occurred_at) AS candidate_source,
         min_by(ranker_version, occurred_at) AS ranker_version
  FROM feed_served GROUP BY feed_request_id, post_id
)
SELECT e.impression_id, e.feed_request_id, e.user_id, e.post_id, e.author_id, e.is_virtual,
       e.exposed_at, e.surface, e.device, e.feed_position, e.exposure_nth,
       f.candidate_source, f.ranker_version,
       bigint(e.visible_ms) AS visible_ms, bigint(e.primary_ms) AS primary_ms,
       e.max_visible_ratio,
       CAST(if(w.ratio > 1, 1, w.ratio) AS DECIMAL(5,4)) AS video_covered_ratio,
       e.visible_ms >= {INTERESTED_MS} AS is_interested, e.visible_ms < {SKIPPED_MS} AS is_skipped,
       {{flags}},
       CASE WHEN d.hid THEN true
            -- 보이기 시작한 시각을 보내는 화면부터 추천 피드에 관심 없음 버튼이 있다.
            WHEN e.user_id IS NOT NULL AND e.surface = 'home_recommended'
             AND e.recorded_at IS NOT NULL THEN false END AS is_not_interested,
       e.is_copied, e.dt
FROM seen e
LEFT JOIN did d ON d.impression_id = e.impression_id
LEFT JOIN watched w ON w.impression_id = e.impression_id
LEFT JOIN served f ON f.feed_request_id = e.feed_request_id AND f.post_id = e.post_id
WHERE e.reason IS NULL
""".format(
    # 비회원과 상세 화면의 노출은 반응을 알 수 없어 비워 둔다.
    flags=", ".join(
        f"CASE WHEN e.user_id IS NOT NULL AND e.is_feed THEN coalesce(d.{did}, false) END AS {name}"
        for did, name in (
            ("opened", "is_detail_opened"),
            ("liked", "is_liked"),
            ("bookmarked", "is_bookmarked"),
            ("commented", "is_commented"),
            ("followed", "is_author_followed"),
        )
    )
)
# 회원이 홈 피드에서 글을 본 한 번과 그 점수. user_interest_live도 이 규칙으로 센다.
MINE_SQL = f"""
  SELECT *, (is_interested OR is_liked OR is_bookmarked OR is_commented OR is_author_followed)
            AND NOT coalesce(is_not_interested, false) AS liked_it,
         CASE WHEN is_not_interested THEN 0
              ELSE least(1, if(is_interested, {WATCHED_POINT}, 0) + if(is_liked, {LIKE_POINT}, 0)
                + if(is_bookmarked OR is_commented OR is_author_followed, {STRONG_POINT}, 0))
         END AS points
  FROM recent WHERE user_id IS NOT NULL AND surface LIKE 'home%'
"""
INTEREST_SQL = f"""
WITH mine AS ({MINE_SQL}), subjects AS (
  SELECT 'author' AS interest_type, author_id AS interest_id, * FROM mine
  UNION ALL
  SELECT 'tag', t.hashtag_id, m.* FROM mine m
  JOIN (SELECT DISTINCT post_id, hashtag_id FROM post_tags WHERE tag_name <> '{SOURCE_TAG}') t
    ON t.post_id = m.post_id
)
SELECT user_id, interest_type, interest_id, count(*) AS impression_count,
       count_if(liked_it) AS interested_count, count_if(is_skipped) AS skipped_count,
       max(exposed_at) AS last_exposed_at, bool_or(is_virtual) AS is_virtual,
       CAST(sum(points) AS DECIMAL(12,2)) AS interest_points
FROM subjects GROUP BY user_id, interest_type, interest_id
"""
# 첨부가 여러 개여도 글은 한 행이다. 학습 자료도 같은 규칙으로 종류를 정한다.
CONTENT_SQL = """
SELECT post_id, CASE WHEN bool_or(media_kind = 'video') THEN 'video' ELSE 'image' END AS kind
FROM {media} WHERE post_id IS NOT NULL AND media_status NOT IN ('failed', 'deleted')
GROUP BY post_id"""
DIM_POST_SQL = f"""
SELECT p.post_id, p.author_id, p.post_status, coalesce(m.kind, 'text') AS content_type,
       p.content_length, p.post_created_at
FROM copied_posts p LEFT JOIN ({CONTENT_SQL.format(media="copied_media")}) m
  ON m.post_id = p.post_id
"""
DIM_DATE_SQL = """
SELECT dt, date(date_trunc('WEEK', dt)) AS week_start, date(date_trunc('MONTH', dt)) AS month_start,
       weekday(dt) AS weekday, weekday(dt) >= 5 AS is_weekend
FROM (SELECT explode(sequence(DATE'2026-01-01', DATE'{last}')) AS dt)
"""


def read(lake: Lake, name: str, days: list[date]):
    """그 사이의 실버 표. 아직 없던 표는 빈 표로, 아직 없던 열은 빈 열로 읽는다."""
    from pyspark.sql import functions as F

    table = f"{CLEAN}/{name}"
    if name in NEW_TABLES and not any(lake.has(table, day) for day in days):
        return lake.spark.createDataFrame([], NEW_TABLES[name])
    frame = lake.read(table, days, merge=True)
    for column, kind in ADDED.get(name, {}).items():
        if column not in frame.columns:
            frame = frame.withColumn(column, F.lit(None).cast(kind))
    return frame


def latest(lake: Lake, table: str, day: date) -> date | None:
    """그날까지의 가장 새 사본."""
    return next(
        (past for past in reversed(days_between(day - timedelta(days=30), day))
         if lake.has(table, past)),
        None,
    )


def saved_at(lake: Lake, table: str, day: date) -> int:
    path = lake.hadoop.Path(lake.path(table, day) + "/_SUCCESS")
    return lake.fs.getFileStatus(path).getModificationTime()


def settled(lake: Lake, day: date) -> bool:
    """다음 날의 기록까지 보고 만든 뒤 바뀐 것이 없는 날. 이때부터 값이 확정이다."""
    after = [day, day + timedelta(days=1)]
    if not lake.has(FACT, day) or not all(lake.has(EXPOSURES, past) for past in after):
        return False
    return all(saved_at(lake, EXPOSURES, past) <= saved_at(lake, FACT, day) for past in after)


def targets(lake: Lake, day: date) -> list[date]:
    """어제와 그제, 그리고 늦게 온 기록 때문에 lake_daily가 다시 만든 날."""
    return [
        past
        for past in days_between(day - timedelta(days=LATE_DAYS), day)
        if lake.has(EXPOSURES, past)
        and (past >= day - timedelta(days=1) or not settled(lake, past))
    ]


def prepare(spark, lake: Lake, days: list[date], copied: date) -> None:
    """앞뒤 하루까지 읽는다. 자정 무렵의 노출과 반응이 서로 다른 날 폴더에 있을 수 있다."""
    around = days_between(days[0] - timedelta(days=1), days[-1] + timedelta(days=1))
    for name in SOURCES:
        frame = read(lake, name, around)
        if name == "post_exposures":
            frame = frame.withColumnRenamed("exposed_at", "recorded_at")
            frame.createOrReplaceTempView("exposures")
        else:
            frame.createOrReplaceTempView(name)
    lake.read(POSTS, [copied]).createOrReplaceTempView("copied_posts")
    listed = latest(lake, VIRTUAL, yesterday())
    members = (
        lake.read(VIRTUAL, [listed]).select("user_id")
        if listed
        else spark.createDataFrame([], "user_id BIGINT")
    )
    members.createOrReplaceTempView("virtual_members")
    spark.sql(POSTS_SQL).createOrReplaceTempView("known_posts")
    spark.sql(SEEN_SQL).cache().createOrReplaceTempView("seen")
    spark.sql(ACTS_SQL).cache().createOrReplaceTempView("acts")
    spark.sql(MATCHED_SQL).cache().createOrReplaceTempView("matched")


def measure(spark, days: list[date]) -> dict[date, dict[str, float]]:
    """저장하기 전에 날마다 잰다. fact, seen, matched, exposures를 읽는다."""
    rows = {
        row.dt: row
        for row in spark.sql(
            """
            SELECT dt, count(*) AS n, count(DISTINCT impression_id) AS ids,
                   count_if(NOT is_copied) AS late_posts,
                   count(DISTINCT CASE WHEN NOT is_copied THEN post_id END) AS late_keys,
                   count_if(surface = 'home_recommended') AS shown,
                   count_if(surface = 'home_recommended' AND candidate_source IS NULL) AS unknown
            FROM fact GROUP BY dt"""
        ).collect()
    }
    total = {r.dt: r["count"] for r in spark.table("exposures").groupBy("dt").count().collect()}
    out = {
        r.dt: r["count"]
        for r in spark.table("seen").where("reason IS NOT NULL").groupBy("dt").count().collect()
    }
    twice = {
        r.dt: r.n
        for r in spark.sql(
            """
            SELECT f.dt, count(*) AS n FROM fact f JOIN matched m USING (impression_id)
            JOIN (SELECT event_id FROM matched GROUP BY event_id
                  HAVING count(DISTINCT impression_id) > 1) t ON t.event_id = m.event_id
            GROUP BY f.dt"""
        ).collect()
    }
    first_served = spark.sql(
        "SELECT min(date(occurred_at + INTERVAL 9 HOURS)) FROM feed_served"
    ).first()[0]
    result = {}
    for day in days:
        row = rows.get(day)
        n, shown = (row.n, row.shown) if row else (0, 0)
        result[day] = {
            "DQ-U06": n - row.ids if row else 0,
            "DQ-C06": abs(total.get(day, 0) - n - out.get(day, 0)),
            "DQ-S10": twice.get(day, 0),
            "DQ-R06": row.late_keys if row else 0,
            "DQ-C07": row.late_posts / n if n else 0,
        }
        # 추천된 이유를 처음 남긴 날은 하루의 일부만 있다. 그다음 날부터 잰다.
        if first_served and day > first_served:
            result[day]["DQ-S12"] = row.unknown / shown if shown else 0
    return result


def build_dims(spark, lake: Lake, engine: Engine, day: date, copied: date) -> dict[str, int]:
    lake.read(MEDIA, [copied]).createOrReplaceTempView("copied_media")
    made = {
        DIM_DATE: (spark.sql(DIM_DATE_SQL.format(last=date(day.year + 1, 12, 31))), "dt"),
        DIM_POST: (spark.sql(DIM_POST_SQL).cache(), "post_id"),
    }
    if copied_members := latest(lake, MEMBERS, yesterday()):
        members = lake.read(MEMBERS, [copied_members])
        users = members.selectExpr("user_id", "status AS user_status", "joined_date", "is_virtual")
        made[DIM_USER] = (users.cache(), "user_id")
    else:  # 회원 사본은 요청서 5의 배치가 만든다. 없어도 노출 표는 만들 수 있다.
        print("회원 사본이 없어 dim_user는 만들지 않았습니다. member_retention을 먼저 실행하세요.")
    sizes = {
        table: frame.selectExpr("count(*) AS n", f"count(DISTINCT {key}) AS keys").first()
        for table, (frame, key) in made.items()
    }
    if save_checks(engine, day, {"DQ-U07": sum(s.n - s["keys"] for s in sizes.values())}):
        raise SystemExit("차원에 겹친 번호가 있어 차원과 사실 표를 바꾸지 않았습니다.")
    for table, (frame, _) in made.items():
        lake.write(frame, table, None)
    return {table.split("/")[1]: size.n for table, size in sizes.items()}


def build_interest(spark, lake: Lake, engine: Engine, day: date) -> int:
    span = days_between(day - timedelta(days=INTEREST_DAYS - 1), day)
    lake.read(FACT, span).createOrReplaceTempView("recent")
    tags = day if lake.has(HASHTAGS, day) else latest(lake, HASHTAGS, yesterday())
    lake.read(HASHTAGS, [tags]).createOrReplaceTempView("post_tags")
    lake.write(spark.sql(INTEREST_SQL), INTEREST, day)
    made = lake.read(INTEREST, [day])
    counted = made.where("interest_type = 'author'").agg({"impression_count": "sum"}).first()[0]
    wanted = spark.table("recent").where("user_id IS NOT NULL AND surface LIKE 'home%'").count()
    save_checks(engine, day, {"DQ-S11": abs(wanted - (counted or 0))})
    return made.count()


def run_day(spark, lake: Lake, engine: Engine, day: date) -> Iterator[tuple[date, dict[str, int]]]:
    from pyspark.sql import functions as F

    if not lake.has(EXPOSURES, day):
        raise SystemExit(f"{day}의 정리가 끝나지 않았습니다. lake_daily를 먼저 실행하세요.")
    copied = latest(lake, POSTS, yesterday())
    if copied is None or (day == yesterday() and copied != day):
        raise SystemExit("어제의 글 사본이 없습니다. db_daily를 먼저 실행하세요.")
    days = targets(lake, day)
    prepare(spark, lake, days, copied)
    yield day, build_dims(spark, lake, engine, day, copied)

    frame = spark.sql(FACT_SQL).where(F.col("dt").isin(days)).cache()
    frame.createOrReplaceTempView("fact")
    broken, made = {}, {}
    for past, observed in measure(spark, days).items():
        if failed := save_checks(engine, past, observed):
            broken[past] = failed
            continue
        rows = frame.where(F.col("dt") == F.lit(past)).drop("dt", "is_copied")
        lake.write(rows, FACT, past)
        made[past] = lake.read(FACT, [past]).count()
    frame.unpersist()
    if made:  # 다시 만든 날이 28일 안에 드는 관심도 다시 센다.
        for past in days_between(min(made), day):
            if lake.has(FACT, past):
                interest = build_interest(spark, lake, engine, past)
                counts = {"fact_feed_impression": made[past]} if past in made else {}
                yield past, counts | {"user_interest_daily": interest}
    if broken:
        raise SystemExit(f"중요한 검사가 실패해 노출 표를 바꾸지 않았습니다: {broken}")
    for table in (FACT, INTEREST):
        if old := lake.prune(table, day):
            print(f"{table}: 보존 기간이 지난 {len(old)}일을 지웠습니다.")


def main() -> None:
    parser = ArgumentParser(description=__doc__.splitlines()[0])
    last = yesterday()
    parser.add_argument(
        "--date", type=date.fromisoformat, default=last, help="한국 시간 날짜. 없으면 어제"
    )
    day = parser.parse_args().date
    if day > last:
        raise SystemExit("아직 끝나지 않은 날은 계산하지 않습니다.")
    engine = create_engine(os.environ["ANALYTICS_DATABASE_URL"])
    with recorded(engine, JOB, day) as run:
        spark = session(f"tmi-feed-daily {day}")
        started = utcnow()
        for past, made in run_day(spark, Lake(spark, os.environ["LAKE_DIR"]), engine, day):
            run["rows"] += sum(made.values())
            show(past, made)
        print(f"{(utcnow() - started).seconds}초 걸렸습니다.")
        spark.stop()


if __name__ == "__main__":
    main()
