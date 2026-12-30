"""최근 5분 동안 관심이 급증한 게시물 찾기 (#261). Spark Structured Streaming으로 항상 켜 둔다.

- Kafka의 행동 토픽에서 피드 노출(post.exposed)을 읽어, 5분 구간을 1분마다 글별로 센다.
- 직전 1시간의 5분당 평균보다 크게 늘어난 글을 tmi_admin.post_surge_5m에 표시한다.
- 같은 구간을 다시 계산하면 행을 바꾼다. 멈췄다 켜져도 체크포인트부터 이어서 읽는다.
- 실행 방법과 기준은 POST_SURGE.md에 있다.
"""

import math
import os
from collections.abc import Iterable
from datetime import UTC, datetime, timedelta
from pathlib import Path

from daily import fake
from sqlalchemy import bindparam, create_engine, text
from sqlalchemy.engine import Engine

TOPIC = "tmi.activity.recorded.v1"
GROUP = "tmi-spark-surge"
# 읽은 위치와 세던 값을 두는 폴더. count()에서 세는 방식을 바꾸면 번호를 올린다.
# 새 번호는 Kafka에 남은 기록을 처음부터 다시 세고, 이전 코드로 되돌리면 이전 번호에서 이어진다.
CHECKPOINT = "post-surge-v3"
INTEREST_MS, SKIP_MS = 5_000, 500  # 체류 시간 집계의 관심 등급과 같다(post_dwell.py).

WINDOW = timedelta(minutes=5)
PAST_WINDOWS = 12  # 비교할 직전 1시간
STORED_VIEWERS = 5
# 저장하지 않은 구간은 본 회원이 5명보다 적었다는 뜻이라 관심 회원을 2명으로 본다.
QUIET = 2.0
MIN_INTERESTED = 10
MIN_TIMES = 3
KEEP = timedelta(days=7)

COLUMNS = (
    "window_end",
    "post_id",
    "exposures",
    "viewers",
    "interested",
    "skipped",
    "usual",
    "is_surge",
    "computed_at",
)
# REPLACE는 같은 구간의 행을 통째로 바꾼다.
SAVE = text(
    f"REPLACE INTO tmi_admin.post_surge_5m ({', '.join(COLUMNS)}) "
    f"VALUES ({', '.join(':' + name for name in COLUMNS)})"
)
PAST = text(
    "SELECT window_end, post_id, interested FROM tmi_admin.post_surge_5m "
    "WHERE window_end >= :first AND window_end < :last AND post_id IN :ids"
).bindparams(bindparam("ids", expanding=True))
CHECK = text("SELECT 1 FROM tmi_admin.post_surge_5m LIMIT 1")
EXPIRE = text("DELETE FROM tmi_admin.post_surge_5m WHERE window_end < :before")


# ---- 판단 ----


def surged(interested: int, usual: float) -> bool:
    """평소의 3배가 넘고, 우연히 몰린 정도(표준편차 5배)도 넘어야 급증이다."""
    needed = max(MIN_INTERESTED, MIN_TIMES * usual, usual + 5 * math.sqrt(usual))
    return interested >= needed


def judge(rows: list[dict], past: dict[tuple[datetime, int], int]) -> None:
    """구간마다 겹치지 않는 직전 12개 구간의 평균과 비교해 usual과 is_surge를 채운다."""
    known = past | {(row["window_end"], row["post_id"]): row["interested"] for row in rows}
    for row in rows:
        before = [
            known.get((row["window_end"] - n * WINDOW, row["post_id"]), QUIET)
            for n in range(1, PAST_WINDOWS + 1)
        ]
        usual = max(QUIET, sum(before) / PAST_WINDOWS)
        row["usual"] = round(usual, 2)
        row["is_surge"] = surged(row["interested"], usual)


def as_time(value) -> datetime:
    return value if isinstance(value, datetime) else datetime.fromisoformat(value)


def save(engine: Engine, counted: Iterable[dict], now: datetime) -> int:
    rows = [dict(row, computed_at=now) for row in counted]
    with engine.begin() as db:
        if rows:
            ends = [row["window_end"] for row in rows]
            found = db.execute(
                PAST,
                {
                    "first": min(ends) - PAST_WINDOWS * WINDOW,
                    "last": max(ends),
                    "ids": sorted({row["post_id"] for row in rows}),
                },
            )
            judge(rows, {(as_time(end), post): interested for end, post, interested in found})
            for first in range(0, len(rows), 1000):
                db.execute(SAVE, rows[first : first + 1000])
        db.execute(EXPIRE, {"before": now - KEEP})
    return sum(row["is_surge"] for row in rows)


# ---- Spark ----


def kafka_options(env: dict[str, str], group: str = GROUP) -> dict[str, str]:
    """다른 파이프라인과 같은 환경 변수를 Spark의 Kafka 옵션으로 바꾼다."""
    options = {
        "kafka.bootstrap.servers": env["KAFKA_BOOTSTRAP_SERVERS"],
        "kafka.group.id": group,  # 작업마다 그룹을 따로 쓴다.
        "subscribe": TOPIC,
        # 처음 켤 때 남아 있는 기록부터 읽어야 "평소"를 알 수 있다.
        "startingOffsets": "earliest",
        "failOnDataLoss": "false",
        # maxOffsetsPerTrigger로 나눠 읽지 않는다. 밀린 기록은 파티션마다 시각이 몇 시간씩 달라서,
        # 앞선 파티션을 읽고 나면 뒤처진 파티션의 기록이 늦게 온 것으로 보여 버려진다.
    }
    protocol = env.get("KAFKA_SECURITY_PROTOCOL", "PLAINTEXT")
    options["kafka.security.protocol"] = protocol
    if protocol.startswith("SASL"):
        user, password = (
            env[name].replace("\\", "\\\\").replace('"', '\\"')
            for name in ("KAFKA_USERNAME", "KAFKA_PASSWORD")
        )
        options["kafka.sasl.mechanism"] = env.get("KAFKA_SASL_MECHANISM", "PLAIN")
        options["kafka.sasl.jaas.config"] = (
            "org.apache.kafka.common.security.plain.PlainLoginModule required "
            f'username="{user}" password="{password}";'
        )
    # 암호화하지 않는 Kafka에는 인증서가 필요 없다. 경로만 남아 있어도 파일을 찾지 않는다.
    if protocol.endswith("SSL") and env.get("KAFKA_CA_FILE"):
        options["kafka.ssl.truststore.type"] = "PEM"
        # 경로가 아니라 내용을 넘긴다. 클러스터에서는 이 파일이 없는 워커도 Kafka에 접속한다.
        options["kafka.ssl.truststore.certificates"] = Path(env["KAFKA_CA_FILE"]).read_text("ascii")
    return options


def kafka_since(spark, group: str, topics: str, start: datetime, **extra: str):
    """그 시각부터 도착한 기록을 한 번 읽는다.

    끝은 자르지 않는다. 끝 시각을 주면 순서가 뒤바뀐 기록 앞에서 멈춘다. 날짜는 읽은 뒤 거른다.
    """
    options = kafka_options(os.environ, group) | {
        "subscribe": topics,
        "startingTimestamp": str(int(start.timestamp() * 1000)),
        # 그 시각 뒤로 새 기록이 없는 파티션은 읽을 것이 없다.
        "startingOffsetsByTimestampStrategy": "latest",
    }
    return spark.read.format("kafka").options(**options, **extra).load()


def count(messages):
    """Kafka 메시지를 5분 구간별, 글별로 센다."""
    from pyspark.sql import functions as F

    schema = (
        "event_id STRING, event_type STRING, occurred_at TIMESTAMP, session_id STRING, "
        "payload STRUCT<post_id: BIGINT, user_id: BIGINT, surface: STRING, visible_ms: BIGINT>"
    )
    event = F.from_json(F.col("value").cast("string"), schema).alias("e")
    # 시계가 빠른 서버의 기록 하나가 기준 시각을 앞당기면 뒤의 정상 기록이 모두 버려진다.
    received = F.least("timestamp", F.current_timestamp())
    exposed = messages.select(received.alias("received"), event).where(
        (F.col("e.event_type") == "post.exposed")
        & F.col("e.payload.surface").startswith("home_")
        & F.col("e.payload.post_id").isNotNull()
        & ~F.expr(fake("e.session_id", "e.payload.user_id"))
        & (F.col("e.occurred_at") <= F.col("received") + F.expr("INTERVAL 1 MINUTE"))
    )
    viewer, ms = F.col("user_id"), F.col("visible_ms")
    return (
        exposed.select("e.event_id", F.col("e.occurred_at").alias("at"), "e.payload.*")
        .withWatermark("at", "2 minutes")  # 화면은 30초마다 모아 보낸다.
        .dropDuplicatesWithinWatermark(["event_id"])
        .groupBy(F.window("at", "5 minutes", "1 minute"), "post_id")
        .agg(
            F.count("*").alias("exposures"),
            # 어림해서 세면(approx_count_distinct) 한 명만 봐도 글마다 6KB를 쓴다. 밀린 기록을
            # 한 번에 읽을 때 메모리가 넘치므로 회원 번호를 모아 센다. 값도 정확하다.
            F.size(F.collect_set(viewer)).alias("viewers"),
            F.size(F.collect_set(F.when(ms >= INTEREST_MS, viewer))).alias("interested"),
            F.count(F.when(ms < SKIP_MS, 1)).alias("skipped"),
        )
        .where(F.col("viewers") >= STORED_VIEWERS)
        .select(
            F.date_format("window.end", "yyyy-MM-dd HH:mm:ss").alias("window_end"),
            "post_id",
            "exposures",
            "viewers",
            "interested",
            "skipped",
        )
    )


def main() -> None:
    from pyspark.sql import SparkSession

    engine = create_engine(os.environ["ANALYTICS_DATABASE_URL"], pool_pre_ping=True)
    with engine.connect() as db:  # 새 기록이 올 때까지 DB 접속 문제가 숨지 않게 먼저 본다.
        db.execute(CHECK)
    spark = (
        SparkSession.builder.appName("tmi-post-surge")
        .config("spark.sql.session.timeZone", "UTC")
        .config("spark.sql.shuffle.partitions", "4")
        # 5일치 30만 건을 한 번에 읽으면 실행기가 기본 한도(768MB)를 넘어 YARN이 끈다.
        # 합쳐서 1152MB. YARN이 컨테이너 하나에 허용하는 최대다.
        .config("spark.executor.memory", "768m")
        .config("spark.executor.memoryOverhead", "384m")
        .getOrCreate()
    )
    spark.sparkContext.setLogLevel("WARN")

    def write(batch, number: int) -> None:
        # datetime으로 받으면 서버 시간대로 바뀐다. UTC 글자로 받아 그대로 쓴다.
        rows = [
            row.asDict() | {"window_end": datetime.fromisoformat(row["window_end"])}
            for row in batch.collect()
        ]
        surges = save(engine, rows, datetime.now(UTC).replace(tzinfo=None))
        print(f"batch {number}: windows {len(rows)}, surges {surges}", flush=True)

    messages = spark.readStream.format("kafka").options(**kafka_options(os.environ)).load()
    query = (
        count(messages)
        .writeStream.outputMode("update")
        .option("checkpointLocation", f"{os.environ['CHECKPOINT_DIR']}/{CHECKPOINT}")
        .trigger(processingTime="1 minute")
        .foreachBatch(write)
        .start()
    )
    ready = False
    while not query.awaitTermination(5):  # 작업이 실패하면 여기서 예외가 난다.
        if not ready and query.status["message"].startswith("Waiting"):
            # 첫 묶음을 읽고 저장까지 했다. 설치 스크립트(install_spark.sh)가 이 줄을 기다린다.
            ready = True
            print("ready", flush=True)


if __name__ == "__main__":
    main()
