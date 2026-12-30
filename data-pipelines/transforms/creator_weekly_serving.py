"""검증된 Gold 작성자 주간 완료본을 MariaDB에 게시한다."""

import hashlib
import json
import math
import re
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from itertools import islice
from tempfile import TemporaryFile
from typing import BinaryIO

from daily import bounds, insert, recorded, utcnow, yesterday
from lake_daily import CHECKS, Check, save_checks
from sqlalchemy import text
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.exc import DBAPIError

JOB = "creator_weekly"
RUN_JOB = "creator_weekly_serving"
REQUIRED_COUNTS = (
    "post_count",
    "hidden_post_count",
    "received_exposure_count",
    "received_view_count",
    "viewer_count",
    "received_like_count",
    "received_bookmark_count",
    "received_comment_count",
    "received_follow_count",
)
OPTIONAL_COUNTS = ("follower_count", "lost_follower_count", "sanction_count")
LIMITED_COUNTS = (
    "engagement_up_streak_weeks",
    "active_week_count_8w",
    "history_week_count",
)
RATES = ("engagement_rate", "engagement_change_ratio")
FLAGS = ("is_suspended", "is_virtual")
METRICS = (
    *REQUIRED_COUNTS,
    *OPTIONAL_COUNTS,
    *LIMITED_COUNTS,
    *RATES,
    *FLAGS,
    "follower_net",
)
COLUMNS = ("week_start", "author_id", *METRICS)
MAX_SAFE_INT = 2**53 - 1
MAX_ID = 2**64 - 1
BATCH_SIZE = 1000
CRITICAL = ("DQ-CR01", "DQ-CR02")
CHECK_IDS = (*CRITICAL, "DQ-CR03", "DQ-CR04")
# Phase 4와 같은 정의를 사용한다. Phase 5의 격리 fixture에서도 이 모듈로 검사한다.
DEFINITIONS = {
    "DQ-CR01": Check(
        "mart.fact_creator_week", "unique", 0, "critical", "creator_growth"
    ),
    "DQ-CR02": Check(
        "mart.fact_creator_week", "row_count_diff", 0, "critical", "creator_growth"
    ),
    "DQ-CR03": Check(
        "mart.fact_creator_week", "reference", 0.01, "warning", "creator_growth"
    ),
    "DQ-CR04": Check(
        "mart.fact_creator_week", "consistency", 0, "warning", "creator_growth"
    ),
}
if any(CHECKS.get(key, value) != value for key, value in DEFINITIONS.items()):
    raise RuntimeError("작성자 주간 품질 검사 정의가 일치하지 않습니다.")
def check_status(name, observed):
    if observed is None:
        return "error"
    return "pass" if observed <= DEFINITIONS[name].threshold else "fail"


@dataclass(frozen=True)
class CompletedWeek:
    """원천 확인·쓰기 완료 후 Gold 생산자가 만든 한 주의 게시 정보."""

    week_start: date
    publication_id: int
    metric_version: str
    is_final: bool
    computed_at: datetime  # UTC naive, 밀리초
    row_count: int
    data_fingerprint: str
    source_fingerprint: str
    source_versions: Mapping
    complete_days: tuple[date, ...]
    member_snapshot: date
    raw_through: date  # lake_daily가 끝까지 반영한 KST 수신 날짜
    checks: Mapping[str, float | None]
    gold_counts: Mapping[str, int] | None = None
    gold_nulls: Mapping[str, int] | None = None


def require(valid: bool, message: str) -> None:
    if not valid:
        raise ValueError(message)


def bounded_integer(value: object, maximum: int, minimum: int = 0) -> bool:
    return type(value) is int and minimum <= value <= maximum


def validate(manifest: CompletedWeek, last_closed: date) -> None:
    monday = manifest.week_start
    sunday = monday + timedelta(days=6)
    require(
        monday.weekday() == 0
        and timedelta(days=0) <= last_closed - sunday < timedelta(days=365),
        "완료된 보존 범위 내 기준 주만 게시할 수 있습니다.",
    )
    require(
        bounded_integer(manifest.publication_id, MAX_ID, 1)
        and bounded_integer(manifest.row_count, MAX_SAFE_INT)
        and bool(re.fullmatch(r"[A-Za-z0-9._-]{1,32}", manifest.metric_version))
        and bool(re.fullmatch(r"[0-9a-f]{64}", manifest.source_fingerprint))
        and bool(re.fullmatch(r"[0-9a-f]{64}", manifest.data_fingerprint))
        and type(manifest.is_final) is bool
        and manifest.computed_at.tzinfo is None
        and manifest.computed_at.microsecond % 1000 == 0,
        "Gold 완료본 형식이 올바르지 않습니다.",
    )
    require(
        manifest.complete_days == tuple(monday + timedelta(days=n) for n in range(7))
        and manifest.member_snapshot == sunday
        and bool(manifest.source_versions),
        "필수 7일, 회원 사본 또는 원천 버전 확인이 완료되지 않았습니다.",
    )
    required_day = sunday + timedelta(days=7 if manifest.is_final else 0)
    require(
        required_day <= manifest.raw_through <= last_closed,
        "지연 자료 반영이 완료되지 않았습니다.",
    )
    effective = bounds(manifest.raw_through)[1].replace(tzinfo=None)
    require(manifest.computed_at >= effective, "원천 마감 전 계산된 완료본입니다.")
    require(
        set(manifest.checks) == set(CHECK_IDS)
        and all(
            value is None
            or (type(value) in (int, float) and math.isfinite(value) and value >= 0)
            for value in manifest.checks.values()
        )
        and all(check_status(key, manifest.checks[key]) == "pass" for key in CRITICAL),
        "중요 품질 검사가 실패했거나 결과가 누락되었습니다.",
    )


def encoded(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")


def source_fingerprint(manifest: CompletedWeek) -> str:
    return hashlib.sha256(encoded([
        manifest.metric_version, manifest.is_final, manifest.source_versions,
        manifest.data_fingerprint,
    ])).hexdigest()


def row_bytes(row: Mapping) -> bytes:
    return encoded(
        [
            row["week_start"].isoformat(),
            row["author_id"],
            *(
                format(row[key], ".4f")
                if key in RATES and row[key] is not None
                else row[key]
                for key in METRICS
            ),
        ]
    ) + b"\n"


def gold_row(raw: Mapping, manifest: CompletedWeek) -> dict:
    try:
        week, author = raw["dt"], raw["author_id"]
        require(
            week == manifest.week_start
            and bounded_integer(author, MAX_ID, 1)
            and raw["is_final"] is manifest.is_final,
            "Gold 행의 주, 계정 또는 확정 상태가 일치하지 않습니다.",
        )
        row = {"week_start": week, "author_id": author}
        for name in (*REQUIRED_COUNTS, *OPTIONAL_COUNTS, *LIMITED_COUNTS):
            value = raw[name]
            if not (name in OPTIONAL_COUNTS and value is None):
                require(
                    bounded_integer(value, MAX_SAFE_INT), f"Gold 횟수 범위 오류: {name}"
                )
            row[name] = value
        require(
            row["active_week_count_8w"] <= row["history_week_count"] <= 8
            and row["engagement_up_streak_weeks"] <= 65535,
            "Gold 주 수가 범위를 벗어났습니다.",
        )
        for name in RATES:
            value = raw[name]
            if value is not None:
                require(
                    isinstance(value, Decimal)
                    and value.is_finite()
                    and Decimal(0) <= value <= Decimal("999.9999")
                    and value == value.quantize(Decimal(".0001")),
                    f"Gold 비율 값 손실: {name}",
                )
            row[name] = value
        reactions = (
            row["received_like_count"]
            + row["received_bookmark_count"]
            + row["received_comment_count"]
        )
        require(
            (row["received_exposure_count"] >= 100)
            == (row["engagement_rate"] is not None)
            and (
                row["engagement_change_ratio"] is None
                or (row["engagement_rate"] is not None and reactions > 0)
            ),
            "Gold 반응률 산출 조건이 맞지 않습니다.",
        )
        for name in FLAGS:
            value = raw[name]
            require(value is None or type(value) is bool, f"Gold 상태 값 오류: {name}")
            row[name] = value
        lost = row["lost_follower_count"]
        row["follower_net"] = (
            None if lost is None else row["received_follow_count"] - lost
        )
        return row
    except KeyError as error:
        raise ValueError(f"Gold 열 누락: {error.args[0]}") from error


def stage(manifest: CompletedWeek, rows: Iterable[Mapping], spool: BinaryIO) -> str:
    gold = hashlib.sha256()
    maria = hashlib.sha256()
    prior_id = 0
    count = 0
    sums = dict.fromkeys(manifest.gold_counts or (), 0)
    nulls = dict.fromkeys(manifest.gold_nulls or (), 0)
    for count, raw in enumerate(rows, 1):
        row = gold_row(raw, manifest)
        author = row["author_id"]
        require(author > prior_id, "Gold 작성자 키가 중복되거나 정렬되지 않았습니다.")
        prior_id = author
        gold.update(encoded(raw) + b"\n")
        for name in sums:
            sums[name] += raw[name] or 0
        for name in nulls:
            nulls[name] += raw[name] is None
        data = row_bytes(row)
        spool.write(data)
        maria.update(data)
    require(
        count == manifest.row_count
        and gold.hexdigest() == manifest.data_fingerprint
        and source_fingerprint(manifest) == manifest.source_fingerprint,
        "Gold 완료 정보와 행 수 또는 fingerprint가 일치하지 않습니다.",
    )
    require(
        (manifest.gold_counts is None or sums == manifest.gold_counts)
        and (manifest.gold_nulls is None or nulls == manifest.gold_nulls),
        "Gold 완료 정보와 합계 또는 NULL 수가 일치하지 않습니다.",
    )
    spool.seek(0)
    return maria.hexdigest()


def staged_rows(spool: BinaryIO, monday: date) -> Iterator[dict]:
    for line in spool:
        row = dict(zip(COLUMNS, json.loads(line), strict=True))
        row["week_start"] = monday
        for name in RATES:
            if row[name] is not None:
                row[name] = Decimal(row[name])
        yield row


def confirm_written(db: Connection, manifest: CompletedWeek, expected: str) -> None:
    digest = hashlib.sha256()
    count = 0
    columns = ", ".join(COLUMNS)
    with db.execution_options(stream_results=True).execute(
        text(
            f"SELECT {columns} FROM tmi_admin.creator_weekly "
            "WHERE week_start = :week ORDER BY author_id"
        ),
        {"week": manifest.week_start},
    ) as results:
        for record in results.mappings():
            row = dict(record)
            for name in FLAGS:
                if row[name] is not None:
                    row[name] = bool(row[name])
            digest.update(row_bytes(row))
            count += 1
    db.execution_options(stream_results=False)
    require(
        count == manifest.row_count
        and digest.hexdigest() == expected,
        "MariaDB와 Gold의 키, 지표 합, NULL 또는 fingerprint가 다릅니다.",
    )


def update_freshness(db: Connection, manifest: CompletedWeek) -> None:
    # freshness 한 행을 확보한 뒤 최신 주를 확인해 다른 주의 동시 게시가 덮어쓰지 않게 한다.
    end = bounds(manifest.week_start + timedelta(days=6))[1].replace(tzinfo=None)
    lag = int((manifest.computed_at - end).total_seconds())
    params = {"job": JOB, "last": end, "at": manifest.computed_at, "lag": lag}
    db.execute(
        text(
            "INSERT INTO tmi_admin.aggregation_freshness "
            "(pipeline, last_event_at, computed_at, lag_seconds) VALUES (:job,:last,:at,:lag) "
            "ON DUPLICATE KEY UPDATE pipeline = VALUES(pipeline)"
        ),
        params,
    )
    latest = db.scalar(
        text("SELECT MAX(week_start) FROM tmi_admin.creator_weekly_publications")
    )
    if latest == manifest.week_start:
        db.execute(
            text(
                "UPDATE tmi_admin.aggregation_freshness SET last_event_at = :last, "
                "computed_at = :at, lag_seconds = :lag WHERE pipeline = :job"
            ),
            params,
        )


def store_week(db: Connection, manifest: CompletedWeek, spool: BinaryIO, expected: str) -> int:
    found = db.execute(
        text(
            "SELECT publication_id, source_fingerprint, is_final "
            "FROM tmi_admin.creator_weekly_publications WHERE week_start = :week FOR UPDATE"
        ),
        {"week": manifest.week_start},
    ).one_or_none()
    if found:
        if found.publication_id == manifest.publication_id:
            require(
                found.source_fingerprint == manifest.source_fingerprint,
                "같은 게시 번호의 fingerprint가 다릅니다.",
            )
            return 0
        require(
            manifest.publication_id > found.publication_id,
            "이미 더 높은 번호가 게시되었습니다.",
        )
        require(
            not found.is_final or manifest.is_final,
            "확정 주를 잠정으로 바꿀 수 없습니다.",
        )
    else:
        # READ COMMITTED에서 빈 PK 행에는 갭 잠금이 없다. 동시 최초 게시는 PK에서 재시도한다.
        db.execute(
            text(
                "INSERT INTO tmi_admin.creator_weekly_publications "
                "(week_start, publication_id, metric_version, is_final, computed_at, published_at, "
                "row_count, source_fingerprint, quality_warning) "
                "VALUES (:week,:publication,:version,:final,:at,:published,"
                ":count,:fingerprint,'[]')"
            ),
            publication_values(manifest),
        )

    db.execute(
        text("DELETE FROM tmi_admin.creator_weekly WHERE week_start = :week"),
        {"week": manifest.week_start},
    )
    rows = staged_rows(spool, manifest.week_start)
    while batch := list(islice(rows, BATCH_SIZE)):
        insert(db, "creator_weekly", COLUMNS, batch)
    confirm_written(db, manifest, expected)
    if save_checks(db, manifest.week_start, dict(manifest.checks)):
        raise ValueError("게시 품질 검사에 실패했습니다.")
    warning = [
        {"check_id": name, "severity": "warning", "status": status}
        for name in CHECK_IDS
        if name not in CRITICAL
        and (status := check_status(name, manifest.checks[name])) != "pass"
    ]
    db.execute(
        text(
            "UPDATE tmi_admin.creator_weekly_publications SET publication_id=:publication, "
            "metric_version=:version, is_final=:final, computed_at=:at, published_at=:published, "
            "row_count=:count, source_fingerprint=:fingerprint, quality_warning=:warning "
            "WHERE week_start=:week"
        ),
        {**publication_values(manifest), "warning": json.dumps(warning)},
    )
    update_freshness(db, manifest)
    return manifest.row_count


def publication_values(manifest: CompletedWeek) -> dict:
    return {
        "week": manifest.week_start,
        "publication": manifest.publication_id,
        "version": manifest.metric_version,
        "final": manifest.is_final,
        "at": manifest.computed_at,
        "published": utcnow(),
        "count": manifest.row_count,
        "fingerprint": manifest.source_fingerprint,
    }


def publish_week(
    engine: Engine, manifest: CompletedWeek, rows: Iterable[Mapping]
) -> int:
    start = yesterday()
    with recorded(
        engine, RUN_JOB, manifest.week_start, backfill=manifest.raw_through != start
    ) as run:
        validate(manifest, start)
        with TemporaryFile(mode="w+b") as spool:
            expected = stage(manifest, rows, spool)
            for attempt in range(3):
                try:
                    with engine.execution_options(
                        isolation_level="READ COMMITTED"
                    ).begin() as db:
                        made = store_week(db, manifest, spool, expected)
                    run["rows"] = made
                    return made
                except DBAPIError as error:
                    if (
                        attempt == 2
                        or not error.orig.args
                        or error.orig.args[0] not in {1062, 1205, 1213}
                    ):
                        raise
                    spool.seek(0)
    raise AssertionError("게시 트랜잭션이 실행되지 않았습니다.")


def from_gold(engine: Engine, frame, manifest: CompletedWeek) -> int:
    """생산자가 확정한 불변 Gold 세대의 Spark DataFrame을 사용한다."""
    return publish_week(
        engine,
        manifest,
        (row.asDict() for row in frame.orderBy("author_id").toLocalIterator()),
    )


def completed_manifest(info: Mapping) -> CompletedWeek:
    """Gold의 원천 증빙과 게시 정보를 제공 트랜잭션 입력으로 변환한다."""
    try:
        monday = date.fromisoformat(info["week_start"])
        days = tuple(monday + timedelta(days=offset) for offset in range(7))
        sunday = days[-1]
        versions = info["source_versions"]
        partitions = versions["partitions"]
        proof = versions["daily_proof"]
        receive_day = date.fromisoformat(proof["receive_day"])
        required = (*days, receive_day)
        require(
            all(partitions.get(f"clean/events/dt={day}") for day in required)
            and bool(partitions.get(f"raw/events/dt={receive_day}"))
            and bool(partitions.get(f"clean/users/dt={sunday}"))
            and bounded_integer(proof["pipeline_run_id"], MAX_ID, 1)
            and all(
                bounded_integer(proof["checks"].get(f"{day}/{check_id}"), MAX_ID, 1)
                for day in required
                for check_id in ("DQ-U03", "DQ-C03", "DQ-C04")
            ),
            "Gold 완료본에 일별 검사 또는 회원 사본 증빙이 없습니다.",
        )
        computed = datetime.fromisoformat(info["computed_at"])
        require(
            computed.utcoffset() == timedelta(0)
            and datetime.fromisoformat(info["cutoff_utc"]) == bounds(sunday)[1]
            and datetime.fromisoformat(info["receive_through_utc"]) == bounds(receive_day)[1],
            "Gold 완료본의 계산 시각과 원천 마감 정보가 일치하지 않습니다.",
        )
        checks = {}
        for check in info["checks"]:
            name, observed = check["check_id"], check["observed"]
            rule = DEFINITIONS[name]
            require(
                name not in checks and check["status"] == check_status(name, observed)
                and check["severity"] == rule.severity and check["expected"] == rule.threshold,
                "Gold 완료본의 품질 규칙이 일치하지 않습니다.",
            )
            checks[name] = observed
        contents = info["contents"]
        gold_columns = {"dt", "author_id", "is_final", *(name for name in METRICS if name != "follower_net")}
        require(
            contents["row_count"] == info["row_count"] and contents["duplicate_keys"] == 0
            and set(contents["counts"]) == {name for name in gold_columns if name.endswith("_count")}
            and set(contents["null_counts"]) == gold_columns,
            "Gold 완료본의 행 수 또는 유일 키 검사 결과가 일치하지 않습니다.",
        )
        return CompletedWeek(
            week_start=monday, publication_id=info["publication_id"],
            metric_version=info["metric_version"], is_final=info["is_final"],
            computed_at=computed.replace(tzinfo=None), row_count=info["row_count"],
            data_fingerprint=contents["data_fingerprint"],
            source_fingerprint=info["source_fingerprint"], source_versions=versions,
            complete_days=days, member_snapshot=sunday, raw_through=receive_day, checks=checks,
            gold_counts=contents["counts"], gold_nulls=contents["null_counts"],
        )
    except (KeyError, TypeError, AttributeError) as error:
        raise ValueError("Gold 완료 정보에 필수 필드가 없거나 형식이 다릅니다.") from error


def publish_completed(engine: Engine, lake, info: Mapping) -> int:
    from creator_publication import read_published

    manifest = completed_manifest(info)
    return from_gold(engine, read_published(lake, info), manifest)


def prune_weeks(engine: Engine) -> int:
    """만료 주의 지표와 상태를 함께 삭제한다. 심사·감사는 승인된 보존 작업에서 정리한다."""
    cutoff = yesterday() - timedelta(days=365 + 6)
    with engine.connect() as db:
        expired = db.scalars(
            text(
                "SELECT week_start FROM tmi_admin.creator_weekly_publications "
                "WHERE week_start <= :cutoff"
            ),
            {"cutoff": cutoff},
        ).all()
    for week in expired:
        with engine.begin() as db:
            params = {"week": week}
            db.execute(
                text(
                    "SELECT week_start FROM tmi_admin.creator_weekly_publications "
                    "WHERE week_start = :week FOR UPDATE"
                ),
                params,
            )
            db.execute(
                text("DELETE FROM tmi_admin.creator_weekly WHERE week_start = :week"),
                params,
            )
            db.execute(
                text(
                    "DELETE FROM tmi_admin.creator_weekly_publications WHERE week_start = :week"
                ),
                params,
            )
    if expired:
        with engine.begin() as db:
            db.execute(
                text(
                    "SELECT pipeline FROM tmi_admin.aggregation_freshness "
                    "WHERE pipeline = :job FOR UPDATE"
                ),
                {"job": JOB},
            )
            if (
                db.scalar(
                    text(
                        "SELECT MAX(week_start) FROM tmi_admin.creator_weekly_publications"
                    )
                )
                is None
            ):
                db.execute(
                    text(
                        "DELETE FROM tmi_admin.aggregation_freshness WHERE pipeline = :job"
                    ),
                    {"job": JOB},
                )
    return len(expired)
