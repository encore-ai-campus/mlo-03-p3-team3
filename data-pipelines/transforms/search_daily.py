"""검색 한 번에 한 행인 mart.fact_search를 만드는 Spark 배치다(요청서 2)."""

import os
from argparse import ArgumentParser
from datetime import date, datetime, timedelta

import search_conversion
from ad_mart import session
from daily import FAKE_IDS, bounds, fake, recorded, show, yesterday
from feed_daily import latest, saved_at
from lake import CLEAN, MART, Lake
from lake_daily import CHECKS, LATE_DAYS, days_between, save_checks, status_of
from lake_daily import JOB as SILVER_JOB
from late import redo
from search_schedule import scheduled_date, successful_updates
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from virtual_members import TABLE as VIRTUAL

JOB = "search_daily"
FACT = f"{MART}/fact_search"
SOURCES = (
    "events",
    "searches",
    "search_refinements",
    "search_clicks",
    "post_exposures",
    "reactions",
    "comment_changes",
)
ONE_DAY = timedelta(days=1)
START_SOURCES = ("events", "searches")

# 첫 검색과 열어 본 계정이 같아야 한다. 비회원은 서버가 검증한 검색 번호로만 잇는다.
CLICKS_SQL = f"""
SELECT c.*
FROM search_clicks c JOIN starts s ON s.search_id = c.search_id AND s.user_id <=> c.user_id
WHERE c.occurred_at >= s.searched_at AND c.occurred_at < s.searched_at + INTERVAL 10 MINUTES
  AND c.object_type IN ('post', 'user', 'tag') AND c.object_id > 0 AND c.rank >= 1
  AND NOT {fake("c.session_id", "c.user_id")}
"""

# 글 상세의 체류 시간은 같은 탭만, 반응은 같은 회원만 연결한다.
# 같은 글을 여러 번 눌렀다면 그 행동 직전의 클릭 하나에만 붙인다.
AFTER_SQL = """
WITH actions AS (
  SELECT event_id, user_id, post_id, session_id, bigint(visible_ms) AS visible_ms,
         coalesce(exposed_at, timestampadd(MILLISECOND, -visible_ms, occurred_at)) AS at
  FROM post_exposures WHERE surface = 'post_detail' AND visible_ms >= 0 AND session_id IS NOT NULL
  UNION ALL
  SELECT event_id, user_id, post_id, NULL, NULL, occurred_at
  FROM reactions WHERE is_added
  UNION ALL
  SELECT event_id, author_id, post_id, NULL, NULL, occurred_at
  FROM comment_changes WHERE event_type = 'comment.created'
), matched AS (
  SELECT a.event_id, a.visible_ms, c.search_id,
         row_number() OVER (PARTITION BY a.event_id ORDER BY c.occurred_at DESC, c.event_id) AS nth
  FROM actions a JOIN clicks c ON c.object_type = 'post' AND c.object_id = a.post_id
    AND c.user_id <=> a.user_id
    AND (a.session_id = c.session_id OR (a.session_id IS NULL AND c.user_id IS NOT NULL))
    AND a.at >= c.occurred_at AND a.at < c.occurred_at + INTERVAL 30 MINUTES
)
SELECT search_id, sum(visible_ms) AS clicked_visible_ms, bool_or(visible_ms IS NULL) AS is_reacted
FROM matched WHERE nth = 1 GROUP BY search_id
"""

FACT_SQL = """
WITH refined AS (
  SELECT s.search_id, int(count(DISTINCT r.event_id)) AS n
  FROM starts s JOIN search_refinements r
    ON s.search_id = r.search_id AND s.keyword_id = r.keyword_id AND s.user_id <=> r.user_id
    AND r.occurred_at >= s.searched_at AND r.occurred_at < s.searched_at + INTERVAL 30 MINUTES
  GROUP BY s.search_id
), clicked AS (
  SELECT search_id, count(DISTINCT event_id) AS n,
         min(struct(occurred_at, event_id, rank, object_type, object_id)) AS first_hit
  FROM clicks GROUP BY search_id
), ordered AS (
  SELECT search_id, user_id, searched_at, keyword_id,
         lead(struct(searched_at, keyword_id)) OVER (
             PARTITION BY user_id ORDER BY searched_at, search_id) AS candidate
  FROM starts WHERE user_id IS NOT NULL
), changes AS (
  -- 회원별로 검색어가 바뀌는 곳만 표시하고 거꾸로 읽는다. A, A, B라면 두 A 모두 B다.
  SELECT search_id, user_id, searched_at, keyword_id,
         last(if(candidate.keyword_id <> keyword_id, candidate, NULL), true) OVER (
           PARTITION BY user_id ORDER BY searched_at DESC, search_id DESC
           ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) AS next_query
  FROM ordered
), future AS (
  -- 같은 시각의 검색들을 한꺼번에 건너뛰고 첫 미래 행과 그 뒤의 변경을 가져온다.
  SELECT search_id, keyword_id,
         min(struct(searched_at, search_id, keyword_id, next_query)) OVER (
           PARTITION BY user_id ORDER BY unix_micros(searched_at) DESC
           RANGE BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING) AS later
  FROM changes
), changed AS (
  SELECT search_id, if(later.keyword_id = keyword_id, later.next_query,
                       struct(later.searched_at, later.keyword_id)) AS next_query
  FROM future
)
SELECT s.search_id, s.user_id, s.keyword_id, s.searched_at, s.search_scope, s.result_count,
       s.latency_ms, s.is_zero_result, coalesce(r.n, 0) AS refinement_count,
       coalesce(c.n, 0L) AS click_count, c.first_hit.rank AS first_click_rank,
       c.first_hit.object_type AS first_click_object_type,
       c.first_hit.object_id AS first_click_object_id,
       timestampdiff(MILLISECOND, s.searched_at, c.first_hit.occurred_at) AS first_click_ms,
       a.clicked_visible_ms, coalesce(a.is_reacted, false) AS is_reacted,
       CASE WHEN q.next_query.searched_at > s.searched_at
             AND q.next_query.searched_at < s.searched_at + INTERVAL 5 MINUTES
            THEN q.next_query.keyword_id END AS requery_keyword_id,
       c.n IS NULL AND s.searched_at + INTERVAL 10 MINUTES <= TIMESTAMP'{end}' AS is_abandoned,
       s.searched_at + INTERVAL 40 MINUTES <= TIMESTAMP'{end}' AS is_final,
       CASE WHEN s.user_id IS NULL THEN false
            WHEN v.user_id IS NOT NULL THEN true
            WHEN {current_list} THEN false END AS is_virtual
FROM starts s
LEFT JOIN refined r USING (search_id)
LEFT JOIN clicked c USING (search_id)
LEFT JOIN changed q USING (search_id)
LEFT JOIN after_click a USING (search_id)
LEFT JOIN virtual_members v ON v.user_id = s.user_id
WHERE s.dt = DATE'{day}'
"""


def hourly_gap(engine: Engine, day: date, count: int) -> float | None:
    """같은 한국 시간 날짜의 시간별 검색 수 합계와 비교한다. 미집계는 0이 아니다."""
    start, end = (at.replace(tzinfo=None) for at in bounds(day))
    with engine.connect() as db:
        total = db.scalar(
            text(
                "SELECT SUM(searches) FROM tmi_admin.search_hourly "
                "WHERE bucket_start >= :start AND bucket_start < :end"
            ),
            {"start": start, "end": end},
        )
    return None if total is None else abs(count - int(total)) / max(int(total), 1)


def complete(lake: Lake, day: date) -> bool:
    return all(lake.has(f"{CLEAN}/{name}", day) for name in SOURCES)


def require_silver(engine: Engine, days: list[date]) -> None:
    """실버 파일 작성 뒤 품질 검사에서 실패한 실행까지 확인한다."""
    query = text(
        "SELECT status FROM tmi_admin.pipeline_runs WHERE job = :job AND partition_dt = :day "
        "ORDER BY id DESC LIMIT 1"
    )
    with engine.connect() as db:
        for day in days:
            if db.scalar(query, {"job": SILVER_JOB, "day": day}) != "success":
                raise SystemExit(
                    f"{day}의 lake_daily 마지막 실행이 성공했는지 확인하세요."
                )


def publish(lake: Lake, rows, day: date) -> None:
    """run_batch.sh의 단일 실행 잠금 안에서 완성된 날짜 폴더만 교체한다."""
    stage = f"{FACT}/_pending"
    path = lake.hadoop.Path
    target = path(lake.path(FACT, day))
    backup = path(lake.path(FACT) + f"/_previous-{day}")
    fs = lake.fs
    if fs.exists(backup):
        raise SystemExit(
            f"{day}의 미완료 교체가 있습니다. {backup}과 {target}을 확인하세요."
        )
    lake.write(rows, stage, day)
    if not lake.has(stage, day):
        raise SystemExit(f"{day}의 임시 검색 표를 완성하지 못했습니다.")
    replacing = fs.exists(target)
    if replacing and not fs.rename(target, backup):
        raise SystemExit(f"{day}의 기존 검색 표를 보관하지 못했습니다.")
    try:
        if not fs.rename(path(lake.path(stage, day)), target):
            raise SystemExit(f"{day}의 검색 표를 교체하지 못했습니다.")
    finally:
        if replacing and not fs.exists(target) and not fs.rename(backup, target):
            raise SystemExit(f"{day}의 검색 표를 {backup}에서 복구하세요.")
    if replacing and not fs.delete(backup, True):
        raise SystemExit(f"{day}의 교체 후 임시 사본 {backup}을 확인하세요.")


def publish_checked(
    lake: Lake, engine: Engine, rows, day: date, checks: dict[str, float | None]
) -> None:
    """교체하지 못한 입력의 통과 기록으로 기존 경고를 해제하지 않는다."""
    failures = {
        name: value for name, value in checks.items() if status_of(name, value) == "fail"
    }
    if any(CHECKS[name].severity == "critical" for name in failures):
        broken = save_checks(engine, day, failures)
        raise SystemExit(f"{day}의 검색 표를 바꾸지 않았습니다. 실패한 검사 {broken}")
    # HDFS 교체와 DB 기록은 하나의 트랜잭션이 아니다. 복구는 게시 후에만 알린다.
    publish(lake, rows, day)
    save_checks(engine, day, checks)


def targets(lake: Lake, day: date, *, changed_only: bool = False) -> list[date]:
    """최근 지연 허용 구간에 실버가 바뀌면 그 날과 자정 직전 검색을 다시 계산한다."""
    result = []
    for past in days_between(day - (LATE_DAYS + 1) * ONE_DAY, day - ONE_DAY):
        if not complete(lake, past):
            continue
        if not changed_only and past == day - ONE_DAY:
            result.append(past)
            continue
        if not complete(lake, past + ONE_DAY):
            continue
        if not lake.has(FACT, past):
            if not changed_only:
                result.append(past)
            continue
        written = saved_at(lake, FACT, past)
        # 열람 자료는 전환에만 필요하다. 원천 복구 시 해당 일자와 자정 전 검색을 함께 갱신한다.
        views = f"{CLEAN}/post_views"
        if any(
            lake.has(views, source) and saved_at(lake, views, source) > written
            for source in (past, past + ONE_DAY)
        ) or any(
            saved_at(lake, f"{CLEAN}/{name}", source) > written
            for name in SOURCES
            for source in input_days(lake, name, [past, past + ONE_DAY])
        ):
            result.append(past)
    return result


def input_days(lake: Lake, name: str, days: list[date]) -> list[date]:
    # 자정 직후 클릭이 전날 검색에 속할 수 있다. 이 클릭도 반응 귀속 순서에 포함한다.
    previous = days[0] - ONE_DAY
    if name in START_SOURCES and lake.has(f"{CLEAN}/{name}", previous):
        return [previous, *days]
    return days


def reused_ids(lake: Lake, starts, day: date) -> int:
    """이웃 날짜의 실버와 다른 날짜의 확정된 출력에서 같은 번호를 찾아낸다."""
    from pyspark.sql import functions as F

    today = starts.where(F.col("dt") == day).select("search_id")
    other = starts.where(F.col("dt") != day).select("search_id")
    marker = lake.hadoop.Path(lake.path(FACT) + "/dt=*/_SUCCESS")
    paths = [
        item.getPath().getParent().toString()
        for item in (lake.fs.globStatus(marker) or [])
        if item.getPath().getParent().getName() != f"dt={day}"
    ]
    if paths:
        other = other.unionByName(lake.spark.read.parquet(*paths).select("search_id"))
    return other.join(today, "search_id", "left_semi").distinct().count()


def facts(lake: Lake, days: list[date], day: date, end: datetime):
    """그날 검색 한 번에 한 행. end(UTC)까지의 후속 행동을 붙인다. (행, 함께 저장해 둔 표)를 준다."""
    from pyspark.sql import functions as F

    spark = lake.spark
    for name in SOURCES:
        frame = lake.read(f"{CLEAN}/{name}", input_days(lake, name, days), merge=True)
        if name == "post_exposures" and "exposed_at" not in frame.columns:
            frame = frame.withColumn("exposed_at", F.lit(None).cast("timestamp"))
        frame.createOrReplaceTempView(name)

    listed = latest(lake, VIRTUAL, yesterday())
    members = (
        lake.read(VIRTUAL, [listed]).select("user_id").distinct()
        if listed
        else spark.createDataFrame([], "user_id BIGINT")
    )
    members.createOrReplaceTempView("virtual_members")
    # 서버의 검색 기록에는 session_id가 없으므로 시험용 회원 번호도 함께 거른다.
    simulated = spark.table("events").where("is_simulated").select("event_id")
    starts = (
        spark.table("searches")
        .where(f"coalesce(user_id, 0) < {FAKE_IDS}")
        .join(simulated, "event_id", "left_anti")
        .withColumnRenamed("occurred_at", "searched_at")
        .cache()
    )
    starts.createOrReplaceTempView("starts")
    clicks = spark.sql(CLICKS_SQL).cache()
    clicks.createOrReplaceTempView("clicks")
    spark.sql(AFTER_SQL).createOrReplaceTempView("after_click")
    query = FACT_SQL.format(
        end=end.strftime("%Y-%m-%d %H:%M:%S"),
        day=day,
        current_list=listed is not None and listed >= day,
    )
    return spark.sql(query), (starts, clicks)


def build(lake: Lake, engine: Engine, day: date) -> int:
    """그날 검색과 다음 날의 후속 행동까지 읽고, 품질 검사를 통과한 날짜만 저장한다."""
    from pyspark.sql import functions as F

    if not complete(lake, day):
        raise SystemExit(f"{day}의 검색 원천이 없습니다. lake_daily를 먼저 실행하세요.")
    days = [day]
    if complete(lake, day + ONE_DAY):
        days.append(day + ONE_DAY)
    elif day < yesterday():
        raise SystemExit(f"{day} 다음 날의 lake_daily가 끝나지 않았습니다.")
    require_silver(engine, input_days(lake, "searches", days))
    rows, (starts, clicks) = facts(lake, days, day, bounds(days[-1])[1])
    rows = rows.cache()
    try:
        sizes = rows.selectExpr(
            "count(*) AS n", "count(DISTINCT search_id) AS ids"
        ).first()
        expected = starts.where(F.col("dt") == day).count()
        checks = {
            "DQ-U08": sizes.n - sizes.ids + reused_ids(lake, starts, day),
            "DQ-C08": abs(sizes.n - expected),
            "DQ-S13": hourly_gap(engine, day, sizes.n),
        }
        publish_checked(lake, engine, rows, day, checks)
        search_conversion.publish(lake, engine, rows, days, sizes.n)
        return sizes.n
    finally:
        rows.unpersist()
        clicks.unpersist()
        starts.unpersist()


def main() -> None:
    parser = ArgumentParser(description=__doc__)
    parser.add_argument(
        "--date", type=date.fromisoformat, help="이 한국 시간 날짜만 다시 계산"
    )
    args = parser.parse_args()
    last = yesterday()
    if args.date and args.date > last:
        raise SystemExit("아직 끝나지 않은 날은 계산하지 않습니다.")
    engine = create_engine(os.environ["ANALYTICS_DATABASE_URL"])
    spark = session(f"tmi-search-daily {args.date or last}")
    try:
        lake = Lake(spark, os.environ["LAKE_DIR"])
        day = args.date or last
        with recorded(engine, JOB, day) as run:
            run["rows"] = build(lake, engine, day)
            show(day, {"fact_search": run["rows"]})
        scheduled = scheduled_date(args.date, last)
        if not args.date or scheduled:
            days = (
                successful_updates(engine, JOB, targets(lake, day, changed_only=True))
                if scheduled
                else targets(lake, day)
            )
            redo(engine, JOB, days, lambda past: build(lake, engine, past))
        lake.prune(FACT, day)
    finally:
        spark.stop()


if __name__ == "__main__":
    main()
