"""검색 경로의 읽기 전용 표본을 node_exporter textfile 형식으로 남긴다.

Logstash와 색인 확인은 각 호스트에서 단발 실행한다. Spark 신호는 usage_hourly가
명시적으로 경로를 지정했을 때만 쓴다. 라벨, 본문, 예외 내용은 내보내지 않는다.
"""

import json
import logging
import math
import os
from argparse import ArgumentParser
from datetime import UTC, datetime
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.request import ProxyHandler, build_opener

logger = logging.getLogger(__name__)
EVENTS = (
    "post.created",
    "post.updated",
    "post.hidden",
    "post.restored",
    "post.deleted",
)
LOGSTASH_URL = "http://127.0.0.1:9600/_node/stats/pipelines/tmi-posts"


def publish(path: Path, source: str, values: dict, now: datetime) -> None:
    """완성된 파일만 보인다. 값이 없는 지표를 0으로 만들지 않는다."""
    if path.suffix != ".prom":
        raise ValueError("textfile 경로는 .prom으로 끝나야 합니다.")
    metrics = {**values, "collected_timestamp_seconds": now.timestamp()}
    lines = []
    for key, value in metrics.items():
        if value is None:
            continue
        number = float(value)
        if math.isfinite(number) and number >= 0:
            lines.append(f"tmi_search_{source}_{key} {number}\n")
    with NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as output:
        temporary = Path(output.name)
        try:
            output.writelines(lines)
            output.close()
            temporary.chmod(0o644)
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)


def logstash_values(stats: dict) -> dict:
    pipeline = stats["pipelines"]["tmi-posts"]
    output = next(
        plugin
        for plugin in pipeline["plugins"]["outputs"]
        if plugin["id"] == "posts_output"
    )
    return {
        "queue_events": pipeline["queue"].get("events_count"),
        "document_failures_total": output.get("documents", {}).get(
            "non_retryable_failures"
        ),
        "bulk_failures_total": output.get("bulk_requests", {}).get("failures"),
    }


def sample(engine) -> list:
    """최근 원장 번호 1천 개 범위에서 게시물 변경 최대 100건의 메타데이터만 읽는다."""
    from sqlalchemy import func, select
    from tmi_sns.modules.events.models import EventOutbox as Event

    with engine.connect() as db:
        last = db.scalar(select(func.max(Event.id))) or 0
        return db.execute(
            select(Event.id, Event.aggregate_id, Event.occurred_at)
            .where(
                Event.id > max(last - 1000, 0),
                Event.id <= last,
                Event.schema_version == 2,
                Event.event_type.in_(EVENTS),
            )
            .order_by(Event.id.desc())
            .limit(100)
        ).all()


def index_values(client, events: list, now: datetime) -> dict:
    """실시간 GET 대신 검색 별칭으로 조회한다. 새 외부 버전은 이전 변경까지 반영한 것이다."""
    if not events:
        return {"sample_events": 0}
    ids = sorted({str(post_id) for _, post_id, _ in events})
    response = client.post(
        "_search",
        json={
            "query": {"ids": {"values": ids}},
            "_source": False,
            "version": True,
            "size": len(ids),
            "track_total_hits": False,
        },
    )
    response.raise_for_status()
    data = response.json()
    if data["timed_out"] or data["_shards"]["failed"]:
        raise ValueError("부분 검색 결과")
    versions = {row["_id"]: row["_version"] for row in data["hits"]["hits"]}
    lag = [
        (now - at.replace(tzinfo=UTC)).total_seconds()
        for seq, post_id, at in events
        if versions.get(str(post_id), 0) < seq
    ]
    return {
        "sample_events": len(events),
        "pending_events": len(lag),
        "oldest_pending_seconds": max(lag, default=0),
    }


def collect(source: str, now: datetime) -> dict:
    if source == "logstash":
        with build_opener(ProxyHandler({})).open(LOGSTASH_URL, timeout=3) as response:
            return logstash_values(json.load(response))

    from sqlalchemy import create_engine
    from tmi_sns.db.elasticsearch import connect

    engine = create_engine(os.environ["TMI_SEARCH_MONITOR_DATABASE_URL"])
    try:
        with connect("tmi-posts", timeout=3) as client:
            return index_values(client, sample(engine), now)
    finally:
        engine.dispose()


def checkpoint_time(spark, checkpoint: str) -> float | None:
    """진행 중인 offsets가 아니라 완료한 commits의 숫자 파일만 확인한다."""
    hadoop = spark._jvm.org.apache.hadoop.fs
    path = hadoop.Path(f"{checkpoint}/commits")
    fs = path.getFileSystem(spark._jsc.hadoopConfiguration())
    committed = [
        item.getModificationTime() / 1000
        for item in fs.listStatus(path)
        if item.isFile() and item.getPath().getName().isdigit()
    ]
    return max(committed, default=None)


def report_usage(spark, checkpoint: str, progress, processed_at, lag, now) -> None:
    path = os.getenv("USAGE_METRICS_FILE")
    if not path:
        return
    try:
        try:
            committed = checkpoint_time(spark, checkpoint)
        except Exception:  # noqa: BLE001 - HDFS·JVM 오류가 집계를 중단하면 안 된다.
            # HDFS 권한 문제 하나로 처리량까지 잃지 않는다.
            committed = None
        sources = (progress or {}).get("sources") or [{}]
        behind = (sources[0].get("metrics") or {}).get("maxOffsetsBehindLatest")
        values = {
            "max_offsets_behind": behind,
            "rows_per_second": (progress or {}).get("processedRowsPerSecond"),
            "processed_timestamp_seconds": processed_at,
            "checkpoint_timestamp_seconds": committed,
            "lag_seconds": lag if behind is not None else None,
        }
        publish(Path(path), "spark", values, now.replace(tzinfo=UTC))
    except (OSError, TypeError, ValueError, KeyError, AttributeError):
        logger.warning("Spark 관제 파일을 갱신하지 못했습니다.")


def main() -> None:
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("source", choices=["index", "logstash"])
    parser.add_argument("path", type=Path)
    args = parser.parse_args()
    now = datetime.now(UTC)
    try:
        values = collect(args.source, now)
        publish(args.path, args.source, values, now)
    except Exception:  # noqa: BLE001 - DB·HTTP 오류에 포함된 인증 정보를 남기지 않는다.
        # 이전 파일은 수집 시각 조건으로 만료시킨다. 접속 정보가 든 예외는 기록하지 않는다.
        raise SystemExit(
            "검색 관제 수집 실패. 연결 및 읽기 권한을 확인하세요."
        ) from None


if __name__ == "__main__":
    main()
