"""안전 관제 사건의 하루 사본과 탐지일별 팩트를 만든다."""

import os
from argparse import ArgumentParser
from datetime import date, timedelta

from ad_mart import session, typed, utc
from daily import bounds, insert, recorded, show, utcnow, yesterday
from lake import CLEAN, KEEP_DAYS, MART, RAW_ROOT, Lake
from lake_daily import LATE_DAYS, days_between
from silver import require
from sqlalchemy import create_engine, text

JOB = "safety_daily"
INCIDENTS = f"{RAW_ROOT}/db_moderation_incidents"
REPORTS = f"{RAW_ROOT}/db_reports"
APPEALS = f"{RAW_ROOT}/db_appeals"
CASES = f"{CLEAN}/safety_cases_db"
EXPOSURES = f"{CLEAN}/post_exposures"
FACT = f"{MART}/fact_safety_case"

# 한 사건에 여러 조치가 있어도 최초 원조치만 연결한다.
COPIES = {
    INCIDENTS: (
        (
            "id BIGINT, target_type STRING, target_id BIGINT, author_id BIGINT, policy_id BIGINT, "
            "source STRING, rule_code STRING, severity STRING, status STRING, first_event_at TIMESTAMP, "
            "detected_at TIMESTAMP, hit_count INT, action_id BIGINT, actioned_at TIMESTAMP"
        ),
        """
        SELECT i.id, i.target_type, i.target_id, COALESCE(p.author_id, c.author_id),
               i.policy_id, i.source, d.rule_code, i.severity, i.status,
               i.first_event_at, i.detected_at, i.hit_count, a.id, a.created_at
        FROM tmi_admin.moderation_incidents i
        LEFT JOIN tmi_admin.detection_policies d ON d.id = i.policy_id
        LEFT JOIN tmi.posts p ON i.target_type = 'post' AND p.id = i.target_id
        LEFT JOIN tmi.comments c ON i.target_type = 'comment' AND c.id = i.target_id
        LEFT JOIN tmi_admin.moderation_actions a ON a.id = (
            SELECT m.id FROM tmi_admin.moderation_actions m
            WHERE m.incident_id = i.id AND m.reverts_action_id IS NULL
            ORDER BY m.created_at, m.id LIMIT 1
        )
        """,
    ),
    REPORTS: (
        "id BIGINT, incident_id BIGINT, reporter_id BIGINT, reason_code STRING, created_at TIMESTAMP",
        "SELECT id, incident_id, reporter_id, reason_code, created_at FROM tmi.reports",
    ),
    APPEALS: (
        "id BIGINT, action_id BIGINT, status STRING, created_at TIMESTAMP, decided_at TIMESTAMP",
        "SELECT id, action_id, status, created_at, decided_at FROM tmi.appeals",
    ),
}


def snapshot(spark, lake, engine, day):
    from pyspark.sql import functions as F

    if not all(lake.has(table, day) for table in COPIES):
        captured = utc(utcnow())
        with engine.connect() as db:
            copies = {
                table: spark.createDataFrame(typed(db, schema, query), schema)
                for table, (schema, query) in COPIES.items()
            }
        if copies[INCIDENTS].isEmpty():
            raise SystemExit("사건이 없어 빈 사본을 저장하지 않습니다.")
        for table, frame in copies.items():
            lake.write(frame.withColumn("captured_at", F.lit(captured)), table, day)
    frames = [lake.read(table, [day]) for table in COPIES]
    return frames


def silver(incidents, reports, appeals):
    from pyspark.sql import functions as F

    totals = reports.groupBy("incident_id").agg(
        F.min("created_at").alias("first_reported_at"),
        F.min_by("reason_code", F.struct("created_at", "id")).alias("reason_code"),
        F.count("*").cast("int").alias("report_count"),
        F.countDistinct("reporter_id").cast("int").alias("reporter_count"),
    )
    decisions = appeals.selectExpr(
        "action_id",
        "status AS appeal_status",
        "created_at AS appealed_at",
        "decided_at AS appeal_decided_at",
    )
    return (
        incidents.drop("dt")
        .withColumnRenamed("id", "incident_id")
        .join(totals, "incident_id", "left")
        .join(decisions, "action_id", "left")
        .fillna(0, ["report_count", "reporter_count"])
    )


def gold(cases, exposures, day: date):
    from pyspark.sql import functions as F

    end = bounds(day)[1]
    start = bounds(day - timedelta(days=KEEP_DAYS[MART] - 1))[0]
    cases = cases.where((F.col("detected_at") >= start) & (F.col("detected_at") < end))
    posts = cases.where("target_type = 'post'").selectExpr(
        "incident_id", "target_id AS post_id", "actioned_at"
    )
    seen = (
        posts.join(exposures, "post_id")
        .where(F.col("seen_at") < F.least("actioned_at", F.lit(end)))
        .groupBy("incident_id")
        .agg(
            F.countDistinct("event_id").alias("pre_action_exposure_count"),
            F.countDistinct("user_id").alias("pre_action_viewer_count"),
        )
    )
    return (
        cases.join(seen, "incident_id", "left")
        .fillna(0, ["pre_action_exposure_count", "pre_action_viewer_count"])
        .selectExpr(
            "incident_id",
            "hit_count",
            "target_id",
            "author_id",
            "policy_id",
            "target_type",
            "source",
            "rule_code",
            "reason_code",
            "severity",
            "coalesce(appeal_status, status) AS final_label",
            "CAST(NULL AS STRING) AS decision_code",
            "first_event_at",
            "first_reported_at",
            "detected_at",
            "actioned_at",
            "appealed_at",
            "appeal_decided_at",
            "report_count",
            "reporter_count",
            "timestampdiff(MILLISECOND, detected_at, actioned_at) AS action_delay_ms",
            "pre_action_exposure_count",
            "pre_action_viewer_count",
            "coalesce(appeal_status IN ('upheld', 'reversed'), status = 'dismissed') AS is_final",
            "to_date(from_utc_timestamp(detected_at, 'Asia/Seoul')) AS dt",
        )
    )


def summary(facts):
    """정책 탐지 사건만 집계한다. 이의 심사 중인 사건은 판정 건수에서 제외한다."""
    from pyspark.sql import functions as F

    return (
        facts.where("rule_code IS NOT NULL")
        .fillna({"severity": "unknown"})
        .groupBy("dt", "rule_code", "severity")
        .agg(
            F.count("*").alias("new_incidents"),
            F.sum("hit_count").alias("raw_hits"),
            F.count_if(F.col("final_label").isin("actioned", "upheld")).alias(
                "confirmed"
            ),
            F.count_if(F.col("final_label").isin("dismissed", "reversed")).alias(
                "false_positive"
            ),
        )
    )


def replace_summary(engine, day, rows):
    start = bounds(day - timedelta(days=KEEP_DAYS[MART] - 1))[0]
    end = bounds(day)[1]
    values = [
        {**row.asDict(), "bucket_start": bounds(row.dt)[0].replace(tzinfo=None)}
        for row in rows
    ]
    with engine.begin() as db:
        db.execute(
            text(
                "DELETE FROM tmi_admin.incident_summary "
                "WHERE bucket_start >= :start AND bucket_start < :end"
            ),
            {"start": start.replace(tzinfo=None), "end": end.replace(tzinfo=None)},
        )
        insert(
            db,
            "incident_summary",
            (
                "bucket_start",
                "rule_code",
                "severity",
                "new_incidents",
                "raw_hits",
                "confirmed",
                "false_positive",
            ),
            values,
        )


def preserve_counts(current, previous, day):
    """늦은 이벤트 반영 기간이 끝난 조치의 집계는 실버가 만료돼도 유지한다."""
    from pyspark.sql import functions as F

    cutoff = bounds(day - timedelta(days=LATE_DAYS))[0]
    keys = ["incident_id", "target_id", "target_type", "actioned_at"]
    counts = ["pre_action_exposure_count", "pre_action_viewer_count"]
    stable = previous.where(F.col("actioned_at") < cutoff).select(
        *keys, *(F.col(c).alias("saved_" + c) for c in counts)
    )
    result = current.join(stable, keys, "left")
    for column in counts:
        result = result.withColumn(column, F.coalesce("saved_" + column, column))
    return result.select(*current.columns)


def run_day(spark, lake, engine, day: date):
    # 지난 사건 상태는 다시 뜰 수 없어 먼저 저장한다.
    incidents, reports, appeals = snapshot(spark, lake, engine, day)
    require(lake, engine, day, EXPOSURES)
    days = [
        d
        for d in days_between(day - timedelta(days=KEEP_DAYS[CLEAN] - 1), day)
        if lake.has(EXPOSURES, d)
    ]
    if not days or len(days) != (day - days[0]).days + 1:
        raise SystemExit("글 노출 실버가 누락됐습니다. lake_daily부터 확인하세요.")
    events = lake.read(EXPOSURES, days, merge=True)
    clock = (
        "coalesce(exposed_at, occurred_at)"
        if "exposed_at" in events.columns
        else "occurred_at"
    )
    exposures = events.selectExpr(
        "post_id", "event_id", "user_id", f"{clock} AS seen_at"
    )
    cases = silver(incidents, reports, appeals)
    count = incidents.count()
    if not count:
        raise SystemExit("사건 사본이 비어 기존 집계를 유지합니다.")
    if (
        cases.select("incident_id").distinct().count() != count
        or cases.count() != count
    ):
        raise SystemExit("사건 수가 다르거나 사건 번호가 중복됐습니다.")
    lake.write(cases, CASES, day)
    facts = gold(lake.read(CASES, [day]), exposures, day).cache()
    try:
        sizes = facts.groupBy("dt").count().collect()
        rows = summary(facts).collect()
        for part in sizes:
            output = facts.where(facts.dt == part.dt).drop("dt")
            if part.dt < day - timedelta(days=LATE_DAYS) and lake.has(FACT, part.dt):
                # 덮어쓸 경로를 Spark가 다시 읽지 않도록 먼저 계산을 끝낸다.
                prior = lake.read(FACT, [part.dt])
                output = preserve_counts(output, prior, day).localCheckpoint(eager=True)
                try:
                    lake.write(output, FACT, part.dt)
                finally:
                    output.unpersist()
            else:
                lake.write(output, FACT, part.dt)
        replace_summary(engine, day, rows)
    finally:
        facts.unpersist()
    for table in [*COPIES, CASES, FACT]:
        lake.prune(table, day)
    return {CASES: count, FACT: sum(row["count"] for row in sizes)}


def main():
    ArgumentParser(description=__doc__).parse_args()
    day = yesterday()
    engine = create_engine(os.environ["ANALYTICS_DATABASE_URL"])
    with recorded(engine, JOB, day) as run:
        spark = session(f"tmi-safety-daily {day}")
        try:
            made = run_day(spark, Lake(spark, os.environ["LAKE_DIR"]), engine, day)
            run["rows"] = sum(made.values())
            show(day, made)
        finally:
            spark.stop()


if __name__ == "__main__":
    main()
