"""심사를 통과한 검색어의 하루 검색량과 같은 날 공개한 글 수를 비교한다."""

import json
import os
import re
import unicodedata
from argparse import ArgumentParser
from datetime import date, timedelta

from ad_mart import session
from daily import bounds, recorded, show, utcnow, yesterday
from db_daily import HASHTAGS, POSTS
from lake import MART, Lake
from search_daily import FACT
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from trend_daily import MIN_PEOPLE, growth_rate, local_day

JOB = "keyword_gap_daily"
TABLE = f"{MART}/{JOB}"
PRIVATE = re.compile(r"(?i)\d(?:[\s()._/‐‑‒–—―−-]*\d){6}|@|https?:|www\.")
SEARCH = text("""
    SELECT k.id, k.normalized, t.doc_count, t.term, p.term, p.doc_count, p.unique_authors
    FROM tmi_admin.trend_keywords_hourly t
    JOIN tmi.search_keywords k ON t.term = k.normalized
    LEFT JOIN tmi_admin.trend_keywords_hourly p
      ON p.bucket_start = :previous AND p.source = t.source AND p.term = t.term
      AND NOT p.is_provisional AND t.growth_rate IS NOT NULL
    WHERE t.bucket_start = :start AND t.source = 'search' AND NOT t.is_provisional
      AND t.unique_authors >= :minimum AND k.review_status = 'approved'
""")
ADD = text("""
    INSERT INTO tmi_admin.trend_topics
      (period_start, period, label, keywords, score, search_to_post_ratio, computed_at)
    VALUES (:day, 'day', :label, :keywords, :score, :ratio, :at)
""")
REFRESH = text("""
    UPDATE tmi_admin.trend_topics
    SET label = :label, keywords = :keywords, score = :score,
        search_to_post_ratio = :ratio, computed_at = :at
    WHERE id = :id
""")


def require_inputs(engine: Engine, day: date) -> int:
    """마지막 성공 이후 실패·진행 중인 날짜에 남은 옛 파일이나 빈 결과를 쓰지 않는다."""
    query = text(
        "SELECT status, rows_written FROM tmi_admin.pipeline_runs "
        "WHERE job = :job AND partition_dt = :day ORDER BY id DESC LIMIT 1"
    )
    counts = {}
    with engine.connect() as db:
        for name in ("search_daily", "trend_daily"):
            run = db.execute(query, {"job": name, "day": day}).first()
            if not run or run.status != "success":
                raise SystemExit(f"{day}의 {name} 마지막 실행이 성공했는지 확인하세요.")
            counts[name] = run.rows_written
        # trend_daily는 태그·검색어와 동시 출현 쌍을 함께 센다. 쌍은 공개 태그가 있어야 생긴다.
        found = db.scalar(
            text(
                "SELECT 1 FROM tmi_admin.trend_keywords_hourly WHERE bucket_start=:at LIMIT 1"
            ),
            {"at": bounds(day)[0].replace(tzinfo=None)},
        )
        if bool(counts["trend_daily"]) != bool(found):
            raise SystemExit(
                f"{day}의 trend_daily 실행 기록과 트렌드 자료가 일치하지 않습니다."
            )
    return counts["search_daily"]


def trends(engine: Engine, day: date):
    """#354의 한국 시간 자정 칸. DB 정렬 규칙상 같아도 실제 단어가 다르면 제외한다."""
    params = {"start": bounds(day)[0].replace(tzinfo=None), "minimum": MIN_PEOPLE}
    params["previous"] = params["start"] - timedelta(days=1)
    with engine.connect() as db:
        # 과거 배치의 증가율은 전일 인원 확인이 없었다. 전일 확정 행으로 다시 계산한다.
        return [
            (
                key,
                word,
                count,
                growth_rate(count, old, people) if prior == word else None,
            )
            for key, word, count, term, prior, old, people in db.execute(SEARCH, params)
            if word == term and not PRIVATE.search(unicodedata.normalize("NFKC", word))
        ]


def compute(lake: Lake, engine: Engine, day: date):
    from decimal import Decimal

    from pyspark.sql import functions as F

    if not lake.has(FACT, day):
        raise SystemExit(
            f"{day}의 검색별 결과가 없습니다. search_daily를 먼저 확인하세요."
        )
    expected = require_inputs(engine, day)
    facts = lake.read(FACT, [day])
    if facts.count() != expected:
        raise SystemExit(
            f"{day}의 search_daily 실행 기록과 검색별 자료가 일치하지 않습니다."
        )
    keywords = lake.spark.createDataFrame(
        [
            (k, term, n, Decimal(str(g)) if g is not None else None)
            for k, term, n, g in trends(engine, day)
        ],
        "keyword_id BIGINT, term STRING, search_count BIGINT, growth_rate DECIMAL(24,10)",
    )
    results = (
        facts.where(
            F.col("user_id").isNotNull() & (local_day(F.col("searched_at")) == day)
        )
        .groupBy("keyword_id")
        .agg(
            F.countDistinct("user_id").alias("members"),
            F.avg(F.col("is_zero_result").cast("int"))
            .cast("decimal(11,10)")
            .alias("zero_rate"),
        )
        .where(F.col("members") >= MIN_PEOPLE)
        .drop("members")
    )
    rows = keywords.join(results, "keyword_id")
    # #354는 작성자가 적어도 행이 없다. 두 스냅샷이 모두 있어야 0건을 확인할 수 있다.
    if lake.has(POSTS, day) and lake.has(HASHTAGS, day):
        posts = lake.read(POSTS, [day]).where(
            (F.col("post_status") == "active")
            & F.col("post_deleted_at").isNull()
            & (local_day(F.col("post_created_at")) == day)
        )
        counts = (
            posts.join(lake.read(HASHTAGS, [day]), "post_id")
            .groupBy(F.col("tag_name").alias("term"))
            .agg(
                F.countDistinct("post_id").alias("n"),
                F.countDistinct("author_id").alias("authors"),
            )
        )
        rows = (
            rows.join(counts, "term", "left")
            .withColumn(
                "content_state",
                F.when(F.col("n").isNull(), "empty")
                .when(F.col("authors") < MIN_PEOPLE, "protected")
                .otherwise("available"),
            )
            .withColumn(
                "post_count",
                F.when(F.col("n").isNull(), 0).when(
                    F.col("authors") >= MIN_PEOPLE, F.col("n")
                ),
            )
            .drop("n", "authors")
        )
    else:
        rows = rows.withColumn("content_state", F.lit("missing")).withColumn(
            "post_count", F.lit(None).cast("bigint")
        )
    return rows.withColumn(
        "search_to_post_ratio",
        F.when(
            F.col("post_count") > 0, F.col("search_count") / F.col("post_count")
        ).cast("decimal(24,10)"),
    ).withColumn(
        "score",
        F.when(F.col("post_count") == 0, F.col("search_count"))
        .otherwise(F.col("search_to_post_ratio"))
        .cast("decimal(24,10)"),
    )


def save(engine: Engine, day: date, rows: list[dict]) -> None:
    """같은 주제의 번호와 심사를 보존한다. 다른 원천·기간의 주제에는 손대지 않는다."""
    at = utcnow()
    with engine.begin() as db:
        lock = " FOR UPDATE" if db.dialect.name in ("mysql", "mariadb") else ""
        query = text(
            "SELECT id, keywords FROM tmi_admin.trend_topics "
            "WHERE period = 'day' AND period_start = :day" + lock
        )
        existing = {}
        for topic_id, raw in db.execute(query, {"day": day}):
            data = json.loads(raw)
            if isinstance(data, dict) and data.get("source") == JOB:
                existing[data["keyword_id"]] = topic_id

        for row in rows:
            key = row["keyword_id"]
            metrics = {
                k: row[k]
                for k in (
                    "search_count",
                    "post_count",
                    "content_state",
                    "growth_rate",
                    "zero_rate",
                )
            }
            data = {"source": JOB, "keyword_id": key, "active": 1, **metrics}
            data["growth_verified"] = metrics["growth_rate"] is not None
            topic_id = existing.pop(key, None)
            db.execute(
                REFRESH if topic_id else ADD,
                {
                    "id": topic_id,
                    "day": day,
                    "label": row["term"],
                    "at": at,
                    "keywords": json.dumps(data, default=str),
                    "score": str(row["score"] or 0),
                    "ratio": str(row["search_to_post_ratio"])
                    if row["search_to_post_ratio"] is not None
                    else None,
                },
            )

        # 표본이 줄거나 심사에서 빠진 주제는 심사 이력만 남기고 검색어와 수치를 지운다.
        for key, topic_id in existing.items():
            db.execute(
                REFRESH,
                {
                    "id": topic_id,
                    "at": at,
                    "label": "",
                    "score": 0,
                    "ratio": None,
                    "keywords": json.dumps(
                        {"source": JOB, "keyword_id": key, "active": 0}
                    ),
                },
            )


def build(lake: Lake, engine: Engine, day: date) -> int:
    # run_batch.sh의 단일 실행 잠금 아래에서 같은 날짜만 교체한다.
    frame = compute(lake, engine, day).cache()
    try:
        lake.write(frame.drop("term"), TABLE, day)
        rows = [row.asDict() for row in frame.collect()]
        save(engine, day, rows)
        return len(rows)
    finally:
        frame.unpersist()


def main() -> None:
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--date", type=date.fromisoformat, default=yesterday())
    day = parser.parse_args().date
    if day > yesterday():
        raise SystemExit("아직 끝나지 않은 날은 계산하지 않습니다.")
    engine = create_engine(os.environ["ANALYTICS_DATABASE_URL"])
    spark = session(f"tmi-keyword-gap-daily {day}")
    try:
        lake = Lake(spark, os.environ["LAKE_DIR"])
        with recorded(engine, JOB, day) as run:
            run["rows"] = build(lake, engine, day)
            show(day, {JOB: run["rows"]})
        lake.prune(TABLE, day)
    finally:
        spark.stop()


if __name__ == "__main__":
    main()
