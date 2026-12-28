"""도배와 반복 활동 찾기. Spark Structured Streaming으로 항상 켜 둔다.

- Kafka에서 댓글, 글, 좋아요·팔로우, 신고를 읽어 회원마다 짧은 시간에 몇 번 했는지 센다.
- 관리자가 켠 탐지 정책(detection_policies)의 기준을 넘으면 사건(moderation_incidents)을 만든다.
- 사건만 만들고 글을 숨기거나 회원을 정지하지 않는다. 판단은 운영자가 한다.
- 켤 때마다 필요한 만큼 Kafka에서 다시 읽는다. 다시 찾은 사건은 dedup_key가 같아 하나로 남는다.
- 실행 방법과 기준은 ABUSE_WATCH.md에 있다.
"""

import json
import math
import os
from collections import Counter, defaultdict
from collections.abc import Iterable
from datetime import UTC, datetime, timedelta
from typing import NamedTuple

from post_surge import kafka_options
from sqlalchemy import bindparam, create_engine, text
from sqlalchemy.engine import Engine
from usage_hourly import BEAT, SAVE_FRESHNESS, is_behind

JOB = "abuse_watch"
GROUP = "tmi-spark-abuse"
TOPICS = (
    "tmi.comments.changed.v1",
    "tmi.posts.changed.v1",
    "tmi.activity.recorded.v1",
    "tmi.ops.recorded.v1",
)
# 규칙, 세는 이벤트, 그 일을 한 회원
RULES = (
    ("N01", ("comment.created",), "author_id"),
    ("N02", ("post.created",), "author_id"),
    ("N03", ("like.added", "like.removed"), "user_id"),
    ("N03", ("follow.created", "follow.removed"), "follower_id"),
    ("N07", ("report.created",), "reporter_id"),
)
STEP = 10  # 초. 이 단위로 모아 센다.
SAME_TEXT = 3  # 같은 내용은 기준의 1/3만 되풀이해도 도배로 본다. 적어도 3번이다.
MARGIN = timedelta(hours=1)  # 늦게 온 기록을 위해 기간보다 더 갖고 있는 시간
IN_KAFKA = timedelta(days=6)

POLICIES = text(
    "SELECT id, rule_code, window_seconds, threshold, severity, created_at "
    "FROM tmi_admin.detection_policies "
    "WHERE is_active = 1 AND target = 'user' AND window_seconds > 0 AND rule_code IN :rules"
).bindparams(bindparam("rules", expanding=True))
LAST = text("SELECT computed_at FROM tmi_admin.aggregation_freshness WHERE pipeline = :job")
RAISE = text(
    "UPDATE tmi_admin.moderation_incidents SET "
    "observed_value = CASE WHEN hit_count < :value THEN :value ELSE observed_value END, "
    "evidence = CASE WHEN hit_count < :value THEN :evidence ELSE evidence END, "
    # 앞의 두 값이 이전 hit_count를 보도록 마지막에 바꾼다.
    "hit_count = CASE WHEN hit_count < :value THEN :value ELSE hit_count END "
    "WHERE dedup_key = :key"
)
OPEN = text(
    "INSERT INTO tmi_admin.moderation_incidents "
    "(source, policy_id, target_type, target_id, severity, status, dedup_key, hit_count, "
    "observed_value, threshold_value, evidence, first_event_at, detected_at) "
    "VALUES ('anomaly_rule', :policy, 'user', :user, :severity, 'open', :key, :value, "
    ":value, :threshold, :evidence, :first, :now)"
)


class Policy(NamedTuple):
    id: int
    rule: str
    window: int
    threshold: int
    severity: str
    since: datetime  # 정책을 만든 시각. 그 전의 일은 보지 않는다.


class Slot:
    """회원 한 명이 10초 동안 한 일."""

    __slots__ = ("total", "first", "texts")

    def __init__(self) -> None:
        self.total, self.first, self.texts = 0, None, Counter()


def as_time(value) -> datetime:
    return value if isinstance(value, datetime) else datetime.fromisoformat(value)


def load_policies(engine: Engine) -> list[Policy]:
    wanted = sorted({rule for rule, _, _ in RULES})
    with engine.connect() as db:
        rows = db.execute(POLICIES, {"rules": wanted}).all()
    return [Policy(*row[:5], as_time(row[5])) for row in rows]


def longest(policies: Iterable[Policy]) -> timedelta:
    return timedelta(seconds=max((policy.window for policy in policies), default=0))


def key_of(policy: Policy, user: int, at: datetime) -> str:
    """관리자 화면의 '탐지 실행'과 같은 이름이라 같은 때의 사건이 둘로 나뉘지 않는다."""
    seconds = at.hour * 3600 + at.minute * 60 + at.second
    return f"{policy.id}:user:{user}:{at.date()}:{seconds // policy.window}"


class Watch:
    """회원별로 최근에 한 일을 세어 두고, 기준을 넘은 구간을 찾는다."""

    def __init__(self) -> None:
        self.slots: dict[tuple[str, int], dict[int, Slot]] = defaultdict(dict)
        self.sent: dict[str, tuple[int, int]] = {}  # 사건 이름 → (저장한 값, 구간의 끝)

    def add(self, rows: Iterable[dict]) -> dict[tuple[str, int], int]:
        """새 기록을 더하고, 바뀐 회원마다 가장 이른 10초 칸을 돌려준다."""
        changed: dict[tuple[str, int], int] = {}
        for row in rows:
            who = row["rule"], row["user_id"]
            slot = self.slots[who].setdefault(row["slot"], Slot())
            slot.total += row["total"]
            slot.first = min(filter(None, (slot.first, row["first_at"])))
            if row["text"] is not None:
                slot.texts[row["text"]] += row["total"]
            changed[who] = min(changed.get(who, row["slot"]), row["slot"])
        return changed

    def judge(self, policies: list[Policy], changed: dict[tuple[str, int], int]) -> list[dict]:
        """기준을 넘은 구간. 같은 사건은 가장 많았던 때의 값 하나만 준다."""
        found: dict[str, dict] = {}
        for (rule, user), earliest in changed.items():
            for policy in policies:
                if policy.rule == rule:
                    for hit in self._over(policy, user, earliest):
                        best = found.get(hit["key"])
                        if best is None or hit["value"] > best["value"]:
                            found[hit["key"]] = hit
        return [hit for key, hit in found.items() if hit["value"] > self.sent.get(key, (0, 0))[0]]

    def _over(self, policy: Policy, user: int, earliest: int) -> Iterable[dict]:
        slots = self.slots[policy.rule, user]
        width = max(1, policy.window // STEP)
        repeated = max(SAME_TEXT, math.ceil(policy.threshold / SAME_TEXT))
        times = sorted(at for at in slots if at > earliest - width)
        start, total, texts = 0, 0, Counter()
        for end in times:
            slot = slots[end]
            total += slot.total
            texts.update(slot.texts)
            while times[start] <= end - width:
                total -= slots[times[start]].total
                texts.subtract(slots[times[start]].texts)
                start += 1
            at = datetime.fromtimestamp(end * STEP, UTC).replace(tzinfo=None)
            same = max((texts[name] for name in slot.texts), default=0)
            many = total >= policy.threshold
            if end < earliest or at < policy.since or not (many or same >= repeated):
                continue
            yield {
                "key": key_of(policy, user, at),
                "end": end,
                "policy": policy.id,
                "user": user,
                "severity": policy.severity,
                "value": total if many else same,
                "threshold": policy.threshold if many else repeated,
                "first": slots[times[start]].first,
                "evidence": json.dumps(
                    {
                        "window_seconds": policy.window,
                        "reason": "count" if many else "same_text",
                        "same_text": same,
                    }
                ),
            }

    def saved(self, hits: Iterable[dict]) -> None:
        for hit in hits:
            self.sent[hit["key"]] = hit["value"], hit["end"]

    def forget(self, now: datetime, held: timedelta) -> None:
        """오래된 칸을 지운다. 늦게 온 기록도 판단한 뒤에 지워진다."""
        limit = int((now - held).replace(tzinfo=UTC).timestamp()) // STEP
        for who in list(self.slots):
            kept = {at: slot for at, slot in self.slots[who].items() if at >= limit}
            if kept:
                self.slots[who] = kept
            else:
                del self.slots[who]
        self.sent = {key: value for key, value in self.sent.items() if value[1] >= limit}


def save(engine: Engine, hits: list[dict], now: datetime) -> int:
    """이미 있는 사건은 횟수만 올리고, 없으면 만든다. 새로 만든 수를 준다."""
    made = 0
    with engine.begin() as db:
        for hit in hits:
            if db.execute(RAISE, hit).rowcount == 0:
                db.execute(OPEN, hit | {"now": now})
                made += 1
    return made


def beat(engine: Engine, last: datetime | None, behind: bool, now: datetime) -> None:
    lag = max(0, int((now - last).total_seconds())) if behind and last else 0
    with engine.begin() as db:
        db.execute(SAVE_FRESHNESS, {"job": JOB, "last": last, "now": now, "lag": lag})


def read_from(last: datetime | None, held: timedelta, now: datetime) -> datetime:
    """마지막으로 본 때부터, 그때의 구간을 채울 만큼 앞에서 읽는다."""
    return max((last or now) - held, now - IN_KAFKA)


# ---- Spark ----


def acts(messages):
    """세어야 할 일만 남긴다: rule, user_id, at, text(내용의 지문)."""
    from pyspark.sql import functions as F

    names = sorted({who for _, _, who in RULES})
    schema = (
        "event_id STRING, event_type STRING, occurred_at TIMESTAMP, payload STRUCT<"
        + ", ".join(f"{name}: BIGINT" for name in names)
        + ", title: STRING, content: STRING>"
    )
    event = F.from_json(F.col("value").cast("string"), schema).alias("e")
    kind = F.col("e.event_type")
    rule = F.coalesce(*(F.when(kind.isin(*kinds), name) for name, kinds, _ in RULES))
    user = F.coalesce(
        *(
            F.when(kind.isin(*kinds), F.col(f"e.payload.{who}")).cast("bigint")
            for _, kinds, who in RULES
        )
    )
    # 띄어쓰기, 문장 부호, 대소문자만 바꾼 것은 같은 내용이다. 내용 대신 숫자 지문만 다룬다.
    body = F.concat_ws(" ", "e.payload.title", "e.payload.content")
    plain = F.regexp_replace(F.lower(body), r"[\s\p{Punct}]+", "")
    return (
        messages.select("timestamp", event)
        .select(
            # 시계가 빠른 서버의 기록 하나가 기준 시각을 앞당기면 뒤의 정상 기록이 모두 버려진다.
            F.least("timestamp", F.current_timestamp()).alias("received"),
            "e.event_id",
            rule.alias("rule"),
            user.alias("user_id"),
            F.col("e.occurred_at").alias("at"),
            F.when(plain != "", F.xxhash64(plain)).alias("text"),
        )
        .where("event_id IS NOT NULL AND rule IS NOT NULL AND user_id IS NOT NULL")
        .where(F.col("at") <= F.col("received") + F.expr("INTERVAL 1 MINUTE"))
        # 받은 시각으로 거른다. 발행기가 멈췄다가 늦게 보낸 기록도 버리지 않는다.
        .withWatermark("received", "10 minutes")
        .dropDuplicatesWithinWatermark(["event_id"])
    )


def counted(batch) -> list[dict]:
    from pyspark.sql import functions as F

    rows = (
        batch.withColumn("slot", F.floor(F.unix_timestamp("at") / STEP))
        .groupBy("rule", "user_id", "slot", "text")
        .agg(
            F.count("*").alias("total"),
            F.date_format(F.min("at"), "yyyy-MM-dd HH:mm:ss.SSS").alias("first_at"),
        )
        .collect()
    )
    return [row.asDict() | {"first_at": datetime.fromisoformat(row.first_at)} for row in rows]


def main() -> None:
    from pyspark.sql import SparkSession

    def clock() -> datetime:
        return datetime.now(UTC).replace(tzinfo=None)

    engine = create_engine(os.environ["ANALYTICS_DATABASE_URL"], pool_pre_ping=True)
    held = longest(load_policies(engine)) + MARGIN
    with engine.connect() as db:
        last = db.scalar(LAST, {"job": JOB})
        db.execute(text("SELECT hit_count FROM tmi_admin.moderation_incidents LIMIT 1"))
    start = read_from(last and as_time(last), held, clock())
    spark = (
        SparkSession.builder.appName("tmi-abuse-watch")
        .config("spark.sql.session.timeZone", "UTC")
        .config("spark.sql.shuffle.partitions", "4")
        .getOrCreate()
    )
    spark.sparkContext.setLogLevel("WARN")
    # 켤 때마다 새로 읽으므로 지난번에 읽은 위치는 지운다.
    folder = f"{os.environ['CHECKPOINT_DIR']}/{JOB}"
    path = spark._jvm.org.apache.hadoop.fs.Path(folder)
    path.getFileSystem(spark._jsc.hadoopConfiguration()).delete(path, True)

    watch, state = Watch(), {"last": None}

    def write(batch, number: int) -> None:
        rows = counted(batch)
        policies = load_policies(engine)
        if longest(policies) + MARGIN > held:
            raise RuntimeError("기간이 더 긴 정책이 생겼습니다. 다시 켜서 앞의 기록부터 읽습니다.")
        hits = watch.judge(policies, watch.add(rows))
        now = clock()
        made = save(engine, hits, now)
        watch.saved(hits)
        watch.forget(now, held)
        seen = [row["first_at"] for row in rows]
        state["last"] = max([*seen, *filter(None, [state["last"]])], default=None)
        print(f"batch {number}: acts {sum(row['total'] for row in rows)}, new {made}", flush=True)

    options = kafka_options(os.environ, GROUP) | {
        "subscribe": ",".join(TOPICS),
        "startingTimestamp": str(int(start.replace(tzinfo=UTC).timestamp() * 1000)),
        "startingOffsetsByTimestampStrategy": "latest",
    }
    # 나눠 읽으면 먼저 읽은 토픽의 시각 때문에 다른 토픽의 앞 기록이 버려진다. 한 번에 읽는다.
    del options["maxOffsetsPerTrigger"]
    query = (
        acts(spark.readStream.format("kafka").options(**options).load())
        .writeStream.outputMode("append")
        .option("checkpointLocation", folder)
        .trigger(processingTime="1 minute")
        .foreachBatch(write)
        .start()
    )
    ready, beaten = False, None
    while not query.awaitTermination(5):
        if not query.status["message"].startswith("Waiting"):
            continue
        now = clock()
        if beaten is None or now - beaten >= BEAT:
            beat(engine, state["last"], is_behind(query.lastProgress), now)
            beaten = now
        if not ready:
            ready = True
            print("ready", flush=True)


if __name__ == "__main__":
    main()
