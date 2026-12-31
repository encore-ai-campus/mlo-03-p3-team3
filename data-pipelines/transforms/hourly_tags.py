"""게시글 변경에서 최근 완료 시간의 공개 태그를 다시 센다."""

import re
import unicodedata
from datetime import datetime, timedelta

from trend_daily import MIN_PEOPLE, POSTS

HOUR = timedelta(hours=1)
PRIVATE = re.compile(r"(?i)\d(?:[\s()._/‐‑‒–—―−-]*\d){6}|@|https?:|www\.")


def count(messages, start: datetime, end: datetime) -> list[tuple]:
    """최신 버전을 먼저 고르고 최초 작성 시간을 사용한다. 세션 시간대는 UTC다."""
    from pyspark.sql import functions as F

    schema = (
        "payload STRUCT<post_id: BIGINT, author_id: BIGINT, status: STRING, "
        "version: BIGINT, tags: ARRAY<STRING>, created_at: TIMESTAMP>"
    )
    posts = (
        messages.where(F.col("topic") == POSTS)
        .select(F.from_json(F.col("value").cast("string"), schema).alias("event"))
        .select("event.payload.*")
        .where("post_id IS NOT NULL AND version IS NOT NULL")
        .groupBy("post_id")
        .agg(
            F.max_by(
                F.struct("author_id", "status", "tags", "created_at"), "version"
            ).alias("post")
        )
        .select("post_id", "post.*")
        .where("status = 'active' AND author_id IS NOT NULL")
        .where(
            (F.col("created_at") >= F.lit(str(start)).cast("timestamp"))
            & (F.col("created_at") < F.lit(str(end)).cast("timestamp"))
        )
    )
    found = (
        posts.select(
            "post_id",
            "author_id",
            F.explode("tags").alias("term"),
            F.date_format("created_at", "yyyy-MM-dd HH:00:00").alias("hour"),
        )
        .groupBy("hour", "term")
        .agg(
            F.countDistinct("post_id").alias("docs"),
            F.countDistinct("author_id").alias("people"),
        )
        .where(F.col("people") >= MIN_PEOPLE)
    )
    return [
        (datetime.fromisoformat(row.hour), row.term, row.docs, row.people)
        for row in found.collect()
        if row.term
        and len(row.term) <= 50
        and not PRIVATE.search(unicodedata.normalize("NFKC", row.term))
    ]


def observed(messages, start, end):
    """유효한 게시물 변경이 확인된 생성 시간만 재계산한다. 빈 입력은 결측이다."""
    from pyspark.sql import functions as F

    schema = "payload STRUCT<post_id: BIGINT, version: BIGINT, created_at: TIMESTAMP>"
    frames = (
        messages.where(F.col("topic") == POSTS)
        .select(F.from_json(F.col("value").cast("string"), schema).alias("event"))
        .select("event.payload.*")
        .where("post_id IS NOT NULL AND version IS NOT NULL AND created_at IS NOT NULL")
        .select(F.date_format("created_at", "yyyy-MM-dd HH:00:00").alias("hour"))
        .distinct()
    )
    return sorted(
        at
        for r in frames.collect()
        if start <= (at := datetime.fromisoformat(r.hour)) < end
    )


def publish(engine, hours, totals, now):
    """처리한 시간만 원자 교체한다. 사전 제외 및 뒤늦게 끝난 이전 집계를 반영하지 않는다."""
    from daily import insert
    from sqlalchemy import DateTime, bindparam, text

    if not hours:
        # 새벽에는 새 글이 없는 시간이 흔하다. 실패로 끝내면 진짜 실패를 알아볼 수 없다.
        print("확인된 게시글 입력이 없어 기존 집계를 유지합니다.")
        return 0
    if any(
        at.tzinfo is not None or at.minute or at.second or at.microsecond
        for at in hours
    ):
        raise ValueError("UTC 정각이 필요합니다.")
    now = now.replace(microsecond=now.microsecond // 1000 * 1000)
    terms = sorted({word for _, word, _, _ in totals})
    statement = text(
        "SELECT name,id FROM tmi.hashtags WHERE review_status='approved' AND name IN :terms"
    ).bindparams(bindparam("terms", expanding=True))
    ids = {}
    columns = (
        "bucket_start",
        "tag_id",
        "posts",
        "unique_authors",
        "computed_at",
        "is_provisional",
    )
    with engine.begin() as db:
        for offset in range(0, len(terms), 500):
            ids.update(
                db.execute(statement, {"terms": terms[offset : offset + 500]}).all()
            )
        sqlite = db.dialect.name == "sqlite"

        def sql_time(at):
            # SQLite의 자동 변환과 ORM의 시간 소수부 길이를 통일한다.
            return at.isoformat(" ", timespec="microseconds") if sqlite else at

        claim = (
            "INSERT INTO tmi_admin.content_tag_hourly "
            "(bucket_start,tag_id,posts,unique_authors,computed_at,is_provisional) "
            "VALUES (:at,0,0,0,:now,1) "
        )
        claim += (
            "ON CONFLICT(bucket_start,tag_id) DO NOTHING"
            if sqlite
            else "ON DUPLICATE KEY UPDATE tag_id=tag_id"
        )
        check = (
            "SELECT computed_at,is_provisional FROM tmi_admin.content_tag_hourly "
            "WHERE bucket_start=:at AND tag_id=0" + ("" if sqlite else " FOR UPDATE")
        )
        accepted = set()
        for at in sorted(set(hours)):
            db.execute(text(claim), {"at": sql_time(at), "now": sql_time(now)})
            last = db.execute(
                text(check).columns(computed_at=DateTime), {"at": sql_time(at)}
            ).one()
            if last.computed_at > now or not last.is_provisional:
                continue
            db.execute(
                text("DELETE FROM tmi_admin.content_tag_hourly WHERE bucket_start=:at"),
                {"at": sql_time(at)},
            )
            accepted.add(at)
        rows = [
            (at, ids[word], n, authors)
            for at, word, n, authors in totals
            if at in accepted and word in ids and authors >= MIN_PEOPLE
        ]
        markers = [(at, 0, 0, 0) for at in sorted(accepted)]
        insert(
            db,
            "content_tag_hourly",
            columns,
            [
                dict(
                    zip(
                        columns,
                        (sql_time(at), tag, posts, people, sql_time(now), True),
                        strict=True,
                    )
                )
                for at, tag, posts, people in markers + rows
            ],
        )
    return len(rows)


def main():
    import os
    from argparse import ArgumentParser
    from datetime import UTC, date

    from ad_mart import session
    from daily import KST, bounds, recorded, utcnow, yesterday
    from members_daily import readable
    from post_surge import kafka_options
    from sqlalchemy import create_engine

    parser = ArgumentParser(description=__doc__)
    parser.add_argument(
        "--date",
        type=date.fromisoformat,
        help="다시 계산할 한국 날짜. 기본은 최근 완료된 두 시간",
    )
    day = parser.parse_args().date
    now = utcnow()
    end = now.replace(minute=0, second=0, microsecond=0)
    start = end - 2 * HOUR
    if day:
        if day > yesterday() or not readable(day, now):
            parser.error("Kafka 보존 범위 안에서 종료된 날짜를 지정하세요.")
        start, end = (at.replace(tzinfo=None) for at in bounds(day))
    options = kafka_options(os.environ, "tmi-spark-content-tag-hourly")
    options.pop("startingOffsets")
    options.update(
        subscribe=POSTS,
        startingTimestamp=str(int(start.replace(tzinfo=UTC).timestamp() * 1000)),
        startingOffsetsByTimestampStrategy="latest",
        failOnDataLoss="true",
    )
    engine = create_engine(os.environ["ANALYTICS_DATABASE_URL"])
    spark = session("tmi-hourly-tags")
    try:
        with recorded(
            engine, "content_tag_hourly", day or (end - HOUR + KST).date()
        ) as run:
            messages = spark.read.format("kafka").options(**options).load().cache()
            hours = observed(messages, start, end)
            totals = count(messages, start, end)
            run["rows"] = publish(engine, hours, totals, now)
    finally:
        spark.stop()
        engine.dispose()


if __name__ == "__main__":
    main()
