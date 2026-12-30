"""lake_daily가 정리한 clean을 읽는 하루 배치가 함께 쓰는 부분. Kafka를 배치마다 다시 읽지 않게 한다."""

from datetime import date, datetime, timedelta

from daily import bounds, yesterday
from lake import CLEAN, Lake
from lake_daily import JOB, LATE_DAYS
from post_surge import TOPIC
from sqlalchemy import bindparam, text
from sqlalchemy.engine import Engine

EVENTS = f"{CLEAN}/events"
# clean에서 세기 시작하는 날. 그 앞은 Kafka에서 확정했으므로 새로 늦은 기록이 왔을 때만 다시 센다.
# 설치가 늦어지면 설치 뒤 처음 계산할 날로 고친다.
SINCE = date(2026, 12, 31)
# lake_daily 자체의 중요 검사. 같은 저장소를 쓰는 다른 배치의 실패는 막지 않는다.
CRITICAL = ("DQ-U03", "DQ-C03", "DQ-C04")
RUN = text(
    "SELECT status FROM tmi_admin.pipeline_runs "
    "WHERE job = :job AND partition_dt = :day ORDER BY id DESC LIMIT 1"
)
CHECKED = text(
    "SELECT check_id, status FROM tmi_admin.dq_check_runs WHERE id IN ("
    "SELECT MAX(id) FROM tmi_admin.dq_check_runs "
    "WHERE partition_dt = :day AND check_id IN :checks GROUP BY check_id)"
).bindparams(bindparam("checks", expanding=True))
# lake_daily는 다시 만든 날마다 DQ-C04를 새로 잰다. 그 뒤에 이 작업이 성공한 적이 없는 날이다.
REBUILT = text(
    "SELECT c.partition_dt, MAX(c.run_at) FROM tmi_admin.dq_check_runs c "
    "WHERE c.check_id = 'DQ-C04' AND c.partition_dt >= :first AND c.partition_dt < :day "
    "AND NOT EXISTS (SELECT 1 FROM tmi_admin.pipeline_runs r WHERE r.job = :job "
    "AND r.partition_dt = c.partition_dt AND r.status = 'success' AND r.started_at > c.run_at) "
    "GROUP BY c.partition_dt ORDER BY c.partition_dt"
)
# 회원 번호가 있는 활동 표와 거기서 더 읽을 열. 팔로우는 지금까지 활동 회원으로 세지 않았다.
ACTED = {
    "post_exposures": ("surface",),
    "post_views": (),
    "video_watches": (),
    "searches": ("keyword_id", "result_count"),
    "search_refinements": (),
    "search_clicks": (),
    "ad_events": (),
    "reactions": (),
    "post_feedback": (),
}
EXTRA = {"keyword_id": "BIGINT", "result_count": "BIGINT", "surface": "STRING"}


def problem(lake: Lake, engine: Engine, day: date, table: str = EVENTS) -> str | None:
    """그날의 clean을 쓰면 안 되는 이유. 쓸 수 있으면 비어 있다."""
    if not lake.has(table, day):
        return f"{table}가 없습니다"
    with engine.connect() as db:
        run = db.scalar(RUN, {"job": JOB, "day": day})
        passed = dict(db.execute(CHECKED, {"day": day, "checks": CRITICAL}).all())
    # 처음 켠 날 한꺼번에 채운 지난 날에는 그날의 실행 기록이 없고 검사 결과만 있다.
    if run != "success" and (run or day == yesterday()):
        return f"lake_daily의 마지막 실행이 성공하지 않았습니다({run or '기록 없음'})"
    if failed := [name for name in CRITICAL if passed.get(name) != "pass"]:
        return f"중요한 검사를 통과하지 못했습니다({', '.join(failed)})"
    return None


def require(lake: Lake, engine: Engine, day: date, table: str = EVENTS) -> None:
    if reason := problem(lake, engine, day, table):
        raise SystemExit(
            f"{day}: {reason}. 저장된 결과는 바꾸지 않았습니다. lake_daily를 먼저 확인하세요."
        )


def rebuilt(engine: Engine, job: str, day: date) -> list[date]:
    """day보다 앞선 날 가운데, 이 작업이 계산한 뒤 lake_daily가 다시 만든 날."""
    with engine.connect() as db:
        found = db.execute(
            REBUILT, {"job": job, "first": day - timedelta(days=LATE_DAYS), "day": day}
        ).all()
    made = {date.fromisoformat(str(past)): datetime.fromisoformat(str(at)) for past, at in found}
    return [past for past, at in made.items() if past >= SINCE or at >= settled(past)]


def settled(past: date) -> datetime:
    """SINCE보다 앞선 날을 lake_daily가 이 시각(UTC) 뒤에 다시 만들었으면 늦은 기록이 온 것이다.

    lake_daily는 늦은 기록이 없어도 이틀 뒤 새벽까지는 그날을 다시 만든다.
    """
    return max(bounds(SINCE)[1], bounds(past + timedelta(days=2))[1]).replace(tzinfo=None)


# ---- Spark ----


def activity(lake: Lake, day: date):
    """행동 토픽의 그날 기록. usage_hourly.events_in이 Kafka에서 만드는 것과 열이 같다."""
    from functools import reduce

    from pyspark.sql import functions as F

    def users(name: str, columns: tuple[str, ...]):
        extra = [
            (F.col(column) if column in columns else F.lit(None)).cast(kind).alias(column)
            for column, kind in EXTRA.items()
        ]
        return lake.read(f"{CLEAN}/{name}", [day]).select("event_id", "user_id", *extra)

    acted = reduce(lambda a, b: a.unionByName(b), (users(*item) for item in ACTED.items()))
    # 시계가 빠른 기기의 기록은 빼고 센다. clean에는 Kafka가 받은 시각 대신 서버가 받은 시각이 있다.
    early = "received_at IS NULL OR occurred_at <= received_at + INTERVAL 1 MINUTE"
    return (
        lake.read(EVENTS, [day])
        .where((F.col("source_topic") == TOPIC) & ~F.col("is_simulated"))
        .where(early)
        .select("event_id", "event_type", F.col("occurred_at").alias("at"), "session_id")
        .join(acted, "event_id", "left")
    )
