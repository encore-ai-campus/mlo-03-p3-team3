"""검색 예약과 수동 재처리의 YARN 제출 인자, 잠금 순서와 실행 이력을 확인한다."""

import os
import shutil
import subprocess
import sys
from datetime import date, datetime
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from sqlalchemy import create_engine, event, text

TRANSFORMS = Path(__file__).resolve().parents[4] / "data-pipelines/transforms"
sys.path.insert(0, str(TRANSFORMS))
import ad_mart  # noqa: E402
import search_rank_hourly as rank  # noqa: E402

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
    monkeypatch.setattr(ad_mart, "session", lambda _: MagicMock())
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
