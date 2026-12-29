"""게시물별 하루 체류 시간 집계 (#256, data-pipelines/transforms/post_dwell.py)."""

import sys
from argparse import ArgumentParser
from datetime import date, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, event, text

sys.path.insert(0, str(Path(__file__).resolve().parents[4] / "data-pipelines/transforms"))
import daily  # noqa: E402
import post_dwell as dwell  # noqa: E402

DAY = date(2026, 12, 22)
NOON = "2026-12-22T03:00:00.000Z"  # 한국 시간 낮 12시
SQL = Path(__file__).resolve().parents[4] / "database/migrations/017_post_dwell_daily.sql"


def one(kind: str, post_id: int, at: str = NOON, session: str = "0c9f0000", **payload) -> dict:
    return {
        "event_id": str(uuid4()),
        "event_type": kind,
        "occurred_at": at,
        "session_id": session,
        "payload": {"post_id": post_id, "user_id": 1} | payload,
    }


def exposed(post_id: int, ms: int, surface: str = "home_latest", **values) -> dict:
    given = {"visible_ms": ms, "surface": surface, "content_type": "text"} | values
    return one("post.exposed", post_id, **given)


def watched(post_id: int, covered: int, duration: int = 10_000) -> dict:
    done = covered >= duration * 0.95
    return one("video.watched", post_id, covered_ms=covered, duration_ms=duration, completed=done)


@pytest.fixture
def db(tmp_path):
    """tmi와 tmi_admin을 따로 둔 SQLite. 표의 열은 실제 SQL 파일에서 가져온다."""
    engine = create_engine(f"sqlite:///{tmp_path / 'main.db'}")

    @event.listens_for(engine, "connect")
    def attach(connection, _record) -> None:
        for name in ("tmi", "tmi_admin"):
            connection.execute(f"ATTACH '{tmp_path / name}.db' AS {name}")
        connection.create_function("CHAR_LENGTH", 1, len)

    columns = [
        line.split("`")[1]
        for line in SQL.read_text(encoding="utf-8").splitlines()
        if line.startswith("    `")
    ]
    assert tuple(columns) == dwell.COLUMNS
    with engine.begin() as connection:
        connection.execute(text("CREATE TABLE tmi.posts (id INTEGER PRIMARY KEY, title, content)"))
        connection.execute(
            text(
                f"CREATE TABLE tmi_admin.post_dwell_daily ({', '.join(columns)}, "
                "PRIMARY KEY (stat_date, post_id))"
            )
        )
        connection.execute(
            text(
                "CREATE TABLE tmi_admin.pipeline_runs (id INTEGER PRIMARY KEY, job, "
                "partition_dt, is_backfill, status, rows_written, started_at, ended_at)"
            )
        )
        connection.execute(
            text("INSERT INTO tmi.posts VALUES (1, :t, :c), (2, :t, :long), (3, :t, :c)"),
            {"t": "가" * 5, "c": "나" * 21, "long": "다" * 2000},
        )
    return engine


def saved(engine, table: str = "post_dwell_daily") -> list[dict]:
    with engine.connect() as connection:
        rows = connection.execute(text(f"SELECT * FROM tmi_admin.{table} ORDER BY 1, 2"))
        return [dict(row._mapping) for row in rows]


def test_matches_hand_calculation(db):
    # 글 1: 0.2초 10번, 1초 10번, 3초 11번, 8초 10번, 20초 10번. 51번 중 가운데는 3초다.
    times = [200] * 10 + [1000] * 10 + [3000] * 11 + [8000] * 10 + [20_000] * 10
    events = [exposed(1, ms, user_id=n % 7) for n, ms in enumerate(times)]
    events += [one("post.viewed", 1), exposed(1, 60_000, "post_detail")]
    dwell.run(db, events, DAY)

    [row] = saved(db)
    del row["computed_at"]
    assert row == {
        "stat_date": "2026-12-22",
        "post_id": 1,
        "content_type": "text",
        "exposures": 51,
        "viewers": 7,
        "grade_skip": 10,
        "grade_skim": 10,
        "grade_view": 11,
        "grade_interest": 10,
        "grade_high": 10,
        "dwell_p50_ms": 3000,
        "expected_ms": 2000,  # 26자 ÷ 초당 13자
        "normalized_p50": 1.5,
        "detail_views": 1,
        "detail_p50_ms": None,
        "video_plays": 0,
        "video_completed": 0,
        "video_watch_p50": None,
    }


def test_grade_edges():
    counts = dwell.grade_counts([0, 499, 500, 1999, 2000, 4999, 5000, 14_999, 15_000, 3_600_000])
    assert list(counts.values()) == [2, 2, 2, 2, 2]


def test_running_twice_gives_same_result(db):
    events = [exposed(1, 3000) for _ in range(60)]
    dwell.run(db, events + events[:20], DAY)  # 같은 이벤트가 두 번 온 경우
    before = saved(db)
    dwell.run(db, events, DAY)
    after = saved(db)
    assert before[0]["exposures"] == 60
    assert [r | {"computed_at": 0} for r in after] == [r | {"computed_at": 0} for r in before]
    # 다시 계산할 때 사라진 글은 남지 않고, 다른 날은 그대로다.
    dwell.run(db, [exposed(3, 3000, at="2026-12-21T03:00:00.000Z")], date(2026, 12, 21))
    dwell.run(db, [exposed(2, 3000)], DAY)
    assert [(r["stat_date"], r["post_id"]) for r in saved(db)] == [
        ("2026-12-21", 3),
        ("2026-12-22", 2),
    ]


def test_one_idle_record_does_not_move_result(db):
    events = [exposed(1, 3000) for _ in range(60)] + [exposed(1, 3_600_000)]
    dwell.run(db, events, DAY)
    [row] = saved(db)
    assert (row["dwell_p50_ms"], row["normalized_p50"]) == (3000, 1.5)


def test_few_exposures_leave_values_empty(db):
    dwell.run(db, [exposed(1, 3000) for _ in range(49)], DAY)
    [row] = saved(db)
    assert (row["exposures"], row["dwell_p50_ms"], row["normalized_p50"]) == (49, None, None)


def test_expected_time_uses_what_feed_shows():
    assert dwell.expected_ms("text", 5, 2000) == dwell.expected_ms("text", 5, 120)
    assert dwell.expected_ms("image", 5, 21) == 2000 + dwell.IMAGE_MS
    assert dwell.expected_ms("text", 1, 1) == dwell.MIN_EXPECTED_MS
    assert dwell.expected_ms("video", 5, 21) is None


def test_video(db):
    events = [exposed(1, 9000, content_type="video") for _ in range(50)]
    events += [watched(1, 10_000)] * 1 + [watched(1, 10_000) for _ in range(29)]
    events += [watched(1, 2500) for _ in range(20)] + [watched(1, 10_900)]
    dwell.run(db, events, DAY)
    [row] = saved(db)
    assert (row["video_plays"], row["video_completed"], row["video_watch_p50"]) == (51, 31, 100.0)
    assert row["expected_ms"] is None and row["dwell_p50_ms"] == 9000


def test_day_is_korean_and_simulated_is_kept_apart(db):
    events = [
        exposed(1, 1000, at="2026-12-21T14:59:59.999Z"),  # 21일 23:59
        exposed(1, 1000, at="2026-12-21T15:00:00.000Z"),  # 22일 0:00
        exposed(1, 1000, at="2026-12-22T14:59:59.999Z"),  # 22일 23:59
        exposed(1, 1000, at="2026-12-22T15:00:00.000Z"),  # 23일 0:00
        exposed(1, 1000, session="feed0257-1", user_id=9_000_000_001),
        exposed(999, 1000),  # 없는 글
        one("post.viewed", 3),  # 노출 기록이 없어 유형을 모르는 글
        {"event_type": "like.added", "payload": {"post_id": 1}},
    ]
    result = dwell.run(db, events, DAY)
    assert [(r["post_id"], r["exposures"]) for r in saved(db)] == [(1, 2)]
    assert result["뺀 글"] == 2


def test_virtual_members_count_but_made_up_ones_do_not(db):
    events = [
        exposed(1, 1000, session="feed0257-1", user_id=26_606),  # 가입해서 쓰는 가상 회원
        exposed(1, 1000, session="feed0257-2", user_id=9_000_000_001),  # DB에 없는 회원
    ]
    dwell.run(db, events, DAY)
    assert [r["exposures"] for r in saved(db)] == [1]
    # 광고 성과는 시뮬레이터가 만든 것을 모두 뺀다.
    assert list(daily.events_of(events, DAY, ("post.exposed",))) == []


def test_empty_or_broken_input_keeps_previous_result(db):
    dwell.run(db, [exposed(1, 3000)], DAY)
    before = saved(db)
    with pytest.raises(SystemExit):
        dwell.run(db, [], DAY)
    with pytest.raises(KeyError):
        dwell.run(db, [exposed(1, 3000), {"event_type": "post.exposed"}], DAY)
    assert saved(db) == before
    runs = saved(db, "pipeline_runs")
    assert [(r["status"], r["rows_written"]) for r in runs] == [
        ("success", 1),
        ("failed", 0),
        ("failed", 0),
    ]
    assert all(r["ended_at"] for r in runs)


def test_simulated_data_never_reaches_a_remote_db(monkeypatch, tmp_path):
    monkeypatch.setenv("ANALYTICS_DATABASE_URL", "mysql+pymysql://u:p@db.example/x")
    args = ["post_dwell.py", "--date", "2026-12-22", "--file", str(tmp_path / "x"), "--simulated"]
    monkeypatch.setattr(sys, "argv", args)
    with pytest.raises(SystemExit, match="이 PC의 DB"):
        dwell.main()


@pytest.mark.parametrize(
    ("now", "day"),
    [
        (datetime(2026, 12, 23, 14, 59), date(2026, 12, 22)),  # 한국 23일 23:59
        (datetime(2026, 12, 23, 15, 0), date(2026, 12, 23)),  # 한국 24일 0:00
        (datetime(2026, 12, 23, 19, 0), date(2026, 12, 23)),  # 타이머가 도는 24일 새벽 4시
    ],
)
def test_date_defaults_to_yesterday_in_korea(monkeypatch, tmp_path, now, day):
    monkeypatch.setenv("ANALYTICS_DATABASE_URL", "sqlite://")
    monkeypatch.setattr(daily, "utcnow", lambda: now)
    source = ["post_dwell.py", "--file", str(tmp_path / "x")]
    monkeypatch.setattr(sys, "argv", source)
    assert daily.start(ArgumentParser(), dwell.KINDS)[0].date == day
    today = str(day + timedelta(days=1))
    monkeypatch.setattr(sys, "argv", [*source, "--date", today])
    with pytest.raises(SystemExit, match="끝나지 않은 날"):
        daily.start(ArgumentParser(), dwell.KINDS)
