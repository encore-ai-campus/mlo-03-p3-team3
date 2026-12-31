"""관리자 통계의 유형별 게시글과 반응. 한 시간마다 도는 Spark 배치다.

- Kafka의 글, 댓글, 행동 토픽을 읽어 tmi_admin.content_hourly의 그 시간 행을 모두 바꾼다.
- 유형은 글에 붙은 파일로 정한다. 동영상이 있으면 video, 사진만 있으면 image, 없으면 text다.
- 지난번 성공한 뒤에 도착한 기록이 일어난 시간부터 다시 센다. 바뀌지 않은 시간은 읽지 않는다.
- 끝난 시간만 센다. 다시 실행해도 결과가 같다. 실행 방법과 기준은 CONTENT_HOURLY.md에 있다.
"""

import os
from argparse import ArgumentParser
from collections.abc import Iterable
from datetime import date, datetime, timedelta

from daily import KST, bounds, fake, insert, recorded, utcnow
from late import oldest
from members_daily import IN_KAFKA, readable
from post_surge import kafka_options
from sqlalchemy import bindparam, create_engine, text
from sqlalchemy.engine import Engine

JOB = "content_hourly"
GROUP = "tmi-spark-content"
TOPICS = "tmi.posts.changed.v1,tmi.comments.changed.v1,tmi.activity.recorded.v1"
RECENT = timedelta(hours=24)  # 이보다 짧게 멈췄다 켜지면 빠진 시간이 저절로 채워진다.
MARGIN = timedelta(minutes=10)  # 지난번이 읽기 시작한 무렵의 기록을 빠뜨리지 않게 겹쳐 읽는다.
HOUR = timedelta(hours=1)
COUNTS = {
    "post.created": "posts_created",
    "post.deleted": "posts_deleted",
    "post.hidden": "posts_hidden",
    "comment.created": "comments_created",
    "like.added": "likes_added",
    "post.viewed": "views",
}
COLUMNS = ("bucket_start", "content_type", *COUNTS.values())
CLEAR = text(
    "DELETE FROM tmi_admin.content_hourly WHERE bucket_start >= :start AND bucket_start < :end"
)
LAST = text(
    "SELECT MAX(started_at) FROM tmi_admin.pipeline_runs "
    "WHERE job = :job AND status = 'success' AND is_backfill = 0"
)
MEDIA = text("SELECT DISTINCT post_id, kind FROM tmi.media_assets WHERE post_id IN :posts")
MEDIA = MEDIA.bindparams(bindparam("posts", expanding=True))


def hours(day: date | None, now: datetime) -> tuple[datetime, datetime]:
    """셀 시간의 처음과 끝(UTC). 날짜를 주면 그날의 끝난 시간까지다."""
    ended = now.replace(minute=0, second=0, microsecond=0)
    if day is None:
        return ended - RECENT, ended
    start, end = (at.replace(tzinfo=None) for at in bounds(day))
    return start, min(end, ended)


def since(engine: Engine, now: datetime) -> datetime:
    """이 시각 뒤에 도착한 기록만 보면 된다. 성공한 지 하루가 넘었으면 지난 24시간이다."""
    with engine.connect() as db:
        last = db.scalar(LAST, {"job": JOB})
    last = datetime.fromisoformat(str(last)) - MARGIN if last else now - RECENT
    return max(last, now - RECENT)


def reach(start: datetime, first: datetime | None, now: datetime) -> datetime:
    """start보다 먼저 일어난 기록이 늦게 왔으면 그 시간부터 센다. Kafka에 남은 만큼만 간다."""
    if first is None or first >= start:
        return start
    kept = (now - IN_KAFKA).replace(minute=0, second=0, microsecond=0) + HOUR
    return min(start, max(first.replace(minute=0, second=0, microsecond=0), kept))


def types_of(engine: Engine, posts: Iterable[int]) -> dict[int, str]:
    """파일이 붙은 글의 유형. 여기에 없는 글은 text다."""
    posts, found = sorted(posts), {}
    with engine.connect() as db:
        for first in range(0, len(posts), 1000):
            for post, kind in db.execute(MEDIA, {"posts": posts[first : first + 1000]}):
                if found.get(post) != "video":
                    found[post] = kind
    return found


def save(engine: Engine, start: datetime, end: datetime, rows: list[dict]) -> int:
    """그 시간들의 행을 모두 바꾼다."""
    with engine.begin() as db:
        db.execute(CLEAR, {"start": start, "end": end})
        insert(db, JOB, COLUMNS, rows)
    return len(rows)


# ---- Spark ----


def events_in(messages, start: datetime, end: datetime):
    """셀 이벤트를 한 번씩만. 이벤트 하나가 두 번 올 수 있다."""
    from pyspark.sql import functions as F

    schema = (
        "event_id STRING, event_type STRING, occurred_at TIMESTAMP, session_id STRING, "
        "payload STRUCT<post_id: BIGINT, user_id: BIGINT>"
    )
    event = F.from_json(F.col("value").cast("string"), schema).alias("e")
    first, last = (F.lit(str(at)).cast("timestamp") for at in (start, end))
    return (
        messages.select(event)
        .where(F.col("e.event_type").isin(*COUNTS))
        .where((F.col("e.occurred_at") >= first) & (F.col("e.occurred_at") < last))
        .where(~F.expr(fake("e.session_id", "e.payload.user_id")))
        .where(F.col("e.payload.post_id").isNotNull())
        .select(
            "e.event_id",
            "e.event_type",
            F.date_trunc("hour", "e.occurred_at").alias("hour"),
            F.col("e.payload.post_id").alias("post_id"),
        )
        .dropDuplicates(["event_id"])
    )


def count(spark, events, types: dict[int, str]) -> list[dict]:
    from pyspark.sql import functions as F

    known = spark.createDataFrame(list(types.items()), "post_id BIGINT, content_type STRING")
    counted = (
        events.join(F.broadcast(known), "post_id", "left")
        .groupBy(
            F.date_format("hour", "yyyy-MM-dd HH:mm:ss").alias("bucket_start"),
            F.coalesce("content_type", F.lit("text")).alias("content_type"),
        )
        .agg(
            *(
                F.count(F.when(F.col("event_type") == kind, 1)).alias(name)
                for kind, name in COUNTS.items()
            )
        )
    )
    # datetime으로 받으면 서버 시간대로 바뀐다. UTC 글자로 받아 그대로 쓴다.
    rows = [row.asDict() for row in counted.collect()]
    return [row | {"bucket_start": datetime.fromisoformat(row["bucket_start"])} for row in rows]


def main() -> None:
    from pyspark.sql import SparkSession

    parser = ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--date", type=date.fromisoformat, help="한국 시간 날짜. 없으면 지난 24시간"
    )
    asked = parser.parse_args().date
    now = utcnow()
    start, end = hours(asked, now)
    if start >= end:
        raise SystemExit("아직 끝난 시간이 없어 계산하지 않습니다.")
    if asked and not readable(asked, now):
        raise SystemExit(f"{asked}의 기록은 Kafka에서 지워졌을 수 있어 계산하지 않습니다.")
    engine = create_engine(os.environ["ANALYTICS_DATABASE_URL"])
    with recorded(engine, JOB, asked or (now + KST).date()) as run:
        spark = (
            SparkSession.builder.appName("tmi-content-hourly")
            .config("spark.sql.session.timeZone", "UTC")
            .config("spark.sql.shuffle.partitions", "4")
            .getOrCreate()
        )
        spark.sparkContext.setLogLevel("WARN")
        if asked is None:
            seen = since(engine, now)
            start = min(seen.replace(minute=0, second=0, microsecond=0), end - HOUR)
            start = reach(start, oldest(spark, GROUP, TOPICS, seen), now)
        # 끝은 자르지 않는다. 끝 시각을 주면 순서가 뒤바뀐 기록 앞에서 멈춘다.
        options = kafka_options(os.environ, GROUP) | {
            "subscribe": TOPICS,
            "startingTimestamp": str(int((start - datetime(1970, 1, 1)).total_seconds() * 1000)),
            "startingOffsetsByTimestampStrategy": "latest",
        }
        messages = spark.read.format("kafka").options(**options).load()
        events = events_in(messages, start, end).cache()
        posts = {row.post_id for row in events.select("post_id").distinct().collect()}
        if not posts and asked is None and end - start < RECENT:
            print(f"{start} ~ {end} UTC: 새 이벤트가 없어 바꾸지 않았습니다.")
            return
        if not posts:
            raise SystemExit("그동안의 이벤트가 없습니다. 저장된 결과는 바꾸지 않았습니다.")
        rows = count(spark, events, types_of(engine, posts))
        run["rows"] = save(engine, start, end, rows)
        spark.stop()
    totals = {name: sum(row[name] for row in rows) for name in COUNTS.values()}
    print(f"{start} ~ {end} UTC:", ", ".join(f"{name} {n:,}" for name, n in totals.items()))


if __name__ == "__main__":
    main()
