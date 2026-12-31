"""검색 예약과 수동 재처리의 YARN 제출 인자, 잠금 순서와 실행 이력을 확인한다."""

import os
import shutil
import subprocess
import sys
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest.mock import MagicMock

import ad_mart
import pytest
import search_daily as gold
import search_quality_hourly as quality
import search_rank_hourly as rank
import search_reformulations_daily as pairs
from sqlalchemy import create_engine, event, text

TRANSFORMS = Path(__file__).resolve().parents[4] / "data-pipelines/transforms"

DAY = "2026-12-30"


@pytest.fixture
def run(tmp_path):
    # 절대 경로를 임시 실행 파일로 바꾸고 YARN 제출 직전의 명령을 기록한다.
    source = (TRANSFORMS / "run_batch.sh").read_text("utf-8")
    source = source.replace("/var/lib/tmi-spark/batch.lock", "batch.lock")
    source = source.replace("/opt/tmi-spark/.venv/bin/python", "driver")
    source = source.replace("/opt/spark/bin/spark-submit", "spark-submit")
    (tmp_path / "run_batch.sh").write_text(source, encoding="utf-8")

    def fake(name, body):
        script = tmp_path / name
        script.write_text("#!/bin/bash\nset -eu\n" + body, encoding="utf-8")
        script.chmod(0o700)

    fake(
        "flock",
        """
if [[ $1 == -w ]]; then
    [[ $* == "-w 600 9" && -e batch.lock && -e /dev/fd/9 ]] || exit 2
    echo lock
    [[ $FAIL != lock ]] || exit 1
    : > locked
elif [[ $1 == -n ]]; then
    [[ $* == "-n -E 75 batch.lock timeout 20m "* ]] || exit 2
    [[ $FAIL != busy ]] || exit 75
    shift 6
    exec "$@"
else
    [[ $1 == batch.lock ]] || exit 2
    echo manual
    shift
    exec "$@"
fi
""",
    )
    fake(
        "date",
        f"""
if [[ $2 == yesterday ]]; then
    [[ $* == "-d yesterday +%F" && $TZ == Asia/Seoul && -e locked && -e /dev/fd/9 ]] || exit 2
    echo {DAY}
else
    exec "$GNU_DATE" "$@"
fi
""",
    )
    fake(
        "driver",
        """
[[ $# == 4 && $1 == -IB && $2 == "$PWD/search_schedule.py" ]] || exit 2
[[ $TZ == UTC && -e locked && -e /dev/fd/9 ]] || exit 2
echo "check $3 $4"
[[ $FAIL != check ]]
""",
    )
    fake(
        "spark-submit",
        """
[[ $1 == --properties-file && $3 == --conf && $5 == "$PWD/"*.py ]] || exit 2
if [[ $TZ == UTC ]]; then [[ -e /dev/fd/9 ]] || exit 2; fi
script=${5##*/}
shift 5
echo "submit $TZ $IS_BACKFILL $script" "$@"
[[ $FAIL != submit ]]
""",
    )

    def invoke(*args, inherited="0", fail=""):
        result = subprocess.run(
            ["bash", "run_batch.sh", *args],
            env={
                "PATH": f"{tmp_path}:{os.defpath}",
                "IS_BACKFILL": inherited,
                "TZ": "Asia/Seoul",
                "FAIL": fail,
                "GNU_DATE": shutil.which("gdate") or "/bin/date",
            },
            cwd=tmp_path,
            capture_output=True,
            text=True,
            check=True,
        )
        return result.stdout.splitlines()

    return invoke


@pytest.mark.parametrize(
    "job",
    [
        "search_daily",
        "search_quality_hourly",
        "search_rank_hourly",
        "search_reformulations_daily",
        "keyword_gap_daily",
    ],
)
def test_daily_schedules_check_yesterday_inside_lock(run, job):
    assert run("--scheduled", job, inherited="1") == [
        "lock",
        f"check {job} {DAY}",
        f"submit UTC 0 {job}.py --date {DAY}",
    ]


def test_hourly_schedules_check_slot_inside_lock_before_expanding_alias(run):
    assert run("--scheduled", "rank_recent", inherited="1") == [
        "lock",
        "check --hourly rank_recent",
        "submit UTC 0 search_rank_hourly.py --recent 2",
    ]
    assert run("--scheduled", "hourly_tags", inherited="1") == [
        "lock",
        "check --hourly hourly_tags",
        "submit UTC 0 hourly_tags.py",
    ]


@pytest.mark.parametrize(
    "args",
    [
        ["rank_recent"],
        ["--scheduled"],
        ["--scheduled", "lake_daily"],
        ["--scheduled", "rank_recent", "--recent", "1"],
        ["--scheduled", "search_daily", "--date", DAY],
    ],
)
def test_invalid_schedule_stops_before_lock(run, args):
    with pytest.raises(subprocess.CalledProcessError) as error:
        run(*args)
    assert error.value.returncode == 2
    assert error.value.stdout == ""


@pytest.mark.parametrize("fail", ["lock", "check"])
@pytest.mark.parametrize(
    "job,guard",
    [
        ("search_daily", f"search_daily {DAY}"),
        ("rank_recent", "--hourly rank_recent"),
        ("hourly_tags", "--hourly hourly_tags"),
    ],
)
def test_blocked_schedules_never_submit(run, fail, job, guard):
    with pytest.raises(subprocess.CalledProcessError) as error:
        run("--scheduled", job, fail=fail)
    expected = ["lock"] if fail == "lock" else ["lock", f"check {guard}"]
    assert error.value.stdout.splitlines() == expected


@pytest.mark.parametrize(
    "job, args, backfill",
    [
        ("search_rank_hourly", ["--recent", "24"], "0"),
        ("search_rank_hourly", ["--recent=1"], "0"),
        ("search_rank_hourly", [], "0"),
        ("hourly_tags", [], "0"),
        ("hourly_tags", ["--date", DAY], "1"),
        ("lake_daily", [], "0"),
        ("lake_daily", ["--date", DAY], "1"),
        ("search_daily", [f"--date={DAY}"], "1"),
        ("member_retention", ["--snapshot-only"], "1"),
        ("feed_ranking", ["--date", DAY, "--days", "28"], "1"),
    ],
)
def test_manual_arguments_and_backfill_flag(run, job, args, backfill):
    inherited = "1" if job == "search_rank_hourly" else "0"
    assert run(job, *args, inherited=inherited) == [
        "manual",
        " ".join(["submit", "Asia/Seoul", backfill, f"{job}.py", *args]),
    ]


def test_daytime_run_is_skipped_while_another_batch_is_running(run):
    assert run("today_search") == ["submit Asia/Seoul 0 today_search.py"]
    assert run("today_search", fail="busy") == ["Another batch is running, skipped"]
    with pytest.raises(subprocess.CalledProcessError):
        run("today_search", fail="submit")


def test_date_range_is_backfilled_in_order(run):
    if sys.platform == "darwin" and not shutil.which("gdate"):
        pytest.skip("날짜 범위 처리에는 GNU date가 필요합니다.")
    result = run("search_rank_hourly", "--from", "2026-12-25", "--to", "2026-12-26")
    assert [line for line in result if line.startswith("submit")] == [
        f"submit Asia/Seoul 1 search_rank_hourly.py --date {day}"
        for day in ("2026-12-25", "2026-12-26")
    ]


def test_rank_run_log(tmp_path, monkeypatch, run):
    # 실행기의 제출 인자를 main에 연결해 동일한 날짜의 확정과 재처리를 구분한다.
    engine = create_engine("sqlite://")

    @event.listens_for(engine, "connect")
    def attach(connection, _record):
        connection.execute("ATTACH DATABASE ? AS tmi_admin", (str(tmp_path / "runs.db"),))

    with engine.begin() as db:
        db.execute(
            text(
                "CREATE TABLE tmi_admin.pipeline_runs (id INTEGER PRIMARY KEY, job, partition_dt, "
                "is_backfill, status, rows_written, started_at, ended_at)"
            )
        )
    monkeypatch.setenv("LAKE_DIR", "unused")
    monkeypatch.setenv("ANALYTICS_DATABASE_URL", "sqlite://")
    monkeypatch.setattr(rank, "create_engine", lambda _: engine)
    monkeypatch.setattr(rank, "utcnow", lambda: datetime(2026, 12, 31, 1, 2))
    monkeypatch.setattr(rank, "yesterday", lambda: date.fromisoformat(DAY))
    apps = []
    monkeypatch.setattr(ad_mart, "session", lambda name: apps.append(name) or MagicMock())
    monkeypatch.setattr(rank, "recent", lambda *_: 2)
    monkeypatch.setattr(rank, "finalize", lambda *_: 24)
    for args in (
        ["--scheduled", "rank_recent"],
        ["--scheduled", "search_rank_hourly"],
        ["search_rank_hourly", "--date", DAY],
    ):
        _, _, flag, script, *options = run(*args)[-1].split()
        monkeypatch.setattr(sys, "argv", [script, *options])
        monkeypatch.setenv("IS_BACKFILL", flag)
        rank.main()
    # 날짜 없는 옛 이름(tmi-search-rank-hourly)은 잠정과 확정이 섞여 있어 다시 쓰지 않는다.
    confirmed = f"tmi-search-rank-hourly {DAY}"
    assert apps == ["tmi-rank-recent", confirmed, confirmed]
    with engine.connect() as db:
        saved = db.execute(
            text(
                "SELECT job, partition_dt, is_backfill, status, rows_written "
                "FROM tmi_admin.pipeline_runs ORDER BY id"
            )
        )
        assert [tuple(row) for row in saved] == [
            ("search_rank_hourly_recent", "2026-12-31", 0, "success", 2),
            ("search_rank_hourly", DAY, 0, "success", 24),
            ("search_rank_hourly", DAY, 1, "success", 24),
        ]
    engine.dispose()


def test_scheduled_jobs_finalize_only_successful_days_with_new_input(run, monkeypatch):
    """어제 실버가 추가되면 전날의 검색과 품질·재검색을 한 번씩만 다시 쓴다."""
    from daily import recorded

    day = date.fromisoformat(DAY)
    past = day - timedelta(days=1)
    monkeypatch.setattr("search_schedule.FIRST_DAY", past)
    engine = create_engine("sqlite://")
    with engine.begin() as db:
        db.exec_driver_sql("ATTACH DATABASE ':memory:' AS tmi_admin")
        db.exec_driver_sql(
            "CREATE TABLE tmi_admin.pipeline_runs (id INTEGER PRIMARY KEY, job, partition_dt, "
            "is_backfill, status, rows_written, started_at, ended_at)"
        )
    monkeypatch.setenv("IS_BACKFILL", "0")
    monkeypatch.setenv("LAKE_DIR", "unused")
    monkeypatch.setenv("ANALYTICS_DATABASE_URL", "sqlite://")
    jobs = (gold, quality, pairs)
    for job in jobs:
        monkeypatch.setattr(job, "create_engine", lambda _: engine)
        monkeypatch.setattr(job, "session", lambda _: MagicMock())
        monkeypatch.setattr(job, "Lake", lambda *_: MagicMock())
        monkeypatch.setattr(job, "yesterday", lambda: day)
        monkeypatch.setattr(job, "build", lambda *_: 5)
    monkeypatch.setattr(gold, "saved_at", lambda _, table, d: 2 if d == day else 1)
    for d in (past - timedelta(days=1), past, day):
        with recorded(engine, "lake_daily", d):
            pass
    for job in jobs:
        with recorded(engine, job.JOB, past):
            pass

    def execute(job, *args):
        _, _, flag, script, *options = run(*args)[-1].split()
        monkeypatch.setattr(sys, "argv", [script, *options])
        monkeypatch.setenv("IS_BACKFILL", flag)
        job.main()

    for job in jobs:
        execute(job, "--scheduled", job.JOB)
    with engine.connect() as db:
        history = db.exec_driver_sql(
            "SELECT job, partition_dt, is_backfill FROM tmi_admin.pipeline_runs "
            "WHERE rows_written=5 ORDER BY id"
        ).all()
    assert history == [
        (job.JOB, d.isoformat(), again) for job in jobs for d, again in ((day, 0), (past, 1))
    ]
    for job in (quality, pairs):
        assert quality.targets(engine, day, job=job.JOB, scheduled=True) == []
    # 같은 날짜를 명시해 수동으로 돌리면 그 날짜만 쓴다.
    for job in jobs:
        execute(job, job.JOB, "--date", DAY)
    with engine.connect() as db:
        assert (
            db.exec_driver_sql(
                "SELECT COUNT(*) FROM tmi_admin.pipeline_runs WHERE rows_written=5"
            ).scalar_one()
            == 9
        )
    engine.dispose()
