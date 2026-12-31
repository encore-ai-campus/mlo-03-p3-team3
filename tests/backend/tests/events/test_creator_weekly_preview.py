"""--preview-week-end: 마감일까지 7일을 잠정 게시본 하나로 쓰는 손 실행 옵션.

Spark 시험은 pyspark 3.5.8과 Java 17이 있을 때만 돈다. 나머지는 옵션 경로의 분기와 게시 검증이다.
"""

import os
import sys
from contextlib import contextmanager
from dataclasses import replace
from datetime import date, datetime, timedelta

import creator_weekly as job
import creator_weekly_serving as serving
import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from tests.events.test_creator_weekly import FOLLOWS, POSTS, SCHEMAS, USERS, at, by_author
from tests.events.test_creator_weekly_serving import make_manifest, make_row

END = date(2026, 12, 31)  # 목요일
KEY = date(2026, 12, 28)  # 그 주 월요일
DAYS = tuple(END - timedelta(days=n) for n in range(6, -1, -1))


def preview_manifest(**changes):
    manifest = make_manifest(
        week=KEY,
        complete_days=DAYS,
        member_snapshot=END,
        raw_through=END,
        computed_at=datetime(2026, 12, 31, 21, 30),
        preview_end=END,
    )
    return replace(manifest, **changes)


def test_the_preview_window_is_seven_days_to_the_end_keyed_by_its_monday():
    assert job.preview_key(END) == KEY
    assert tuple(job.preview_days(END)) == DAYS == tuple(job.window(KEY, END))
    assert DAYS[0] == date(2026, 12, 25)
    assert job.window(KEY, None) == job.week_days(KEY)  # 정기 실행은 그대로 월~일
    with pytest.raises(ValueError, match="미리 보기 마감일"):
        job.window(KEY - timedelta(weeks=1), END)


def test_serving_accepts_the_preview_week_the_day_after_it_ends():
    serving.validate(preview_manifest(), END)
    with pytest.raises(ValueError, match="잠정으로만"):
        serving.validate(preview_manifest(is_final=True), END)
    with pytest.raises(ValueError, match="필수 7일"):
        serving.validate(preview_manifest(complete_days=tuple(job.week_days(KEY))), END)
    with pytest.raises(ValueError, match="회원 사본"):
        serving.validate(preview_manifest(member_snapshot=KEY + timedelta(days=6)), END)
    with pytest.raises(ValueError, match="게시 주 안에"):
        serving.validate(preview_manifest(preview_end=KEY + timedelta(days=7)), END)
    with pytest.raises(ValueError, match="보존 범위"):  # 끝나지 않은 날은 게시하지 않는다
        serving.validate(preview_manifest(), END - timedelta(days=1))


def gold_info(preview_end=None, monday=KEY):
    """creator_weekly.build_week가 남기는 완료 정보 중 게시 단계가 읽는 것."""
    days = serving.covered_days(monday, preview_end)
    end = days[-1]
    partitions = {f"clean/events/dt={day}": "v" for day in days}
    partitions |= {f"raw/events/dt={end}": "v", f"clean/users/dt={end}": "v"}
    checks = {f"{day}/{name}": 1 for day in days for name in ("DQ-U03", "DQ-C03", "DQ-C04")}
    versions = {
        "partitions": partitions,
        "daily_proof": {"receive_day": end.isoformat(), "pipeline_run_id": 1, "checks": checks},
        "prior_publications": {},
    }
    if preview_end is not None:
        versions["preview_week_end"] = preview_end.isoformat()
    columns = {"dt", "author_id", "is_final", *(n for n in serving.METRICS if n != "follower_net")}
    return {
        "week_start": monday.isoformat(),
        "publication_id": 1,
        "metric_version": "creator-growth-v1",
        "is_final": False,
        "computed_at": "2026-12-31T21:30:00.000Z",
        "cutoff_utc": job.bounds(end)[1].isoformat(),
        "receive_through_utc": job.bounds(end)[1].isoformat(),
        "row_count": 0,
        "source_fingerprint": "a" * 64,
        "source_versions": versions,
        "checks": [
            {
                "check_id": name,
                "severity": serving.CHECKS[name].severity,
                "status": "pass",
                "observed": 0,
                "expected": serving.CHECKS[name].threshold,
            }
            for name in serving.CHECK_IDS
        ],
        "contents": {
            "row_count": 0,
            "duplicate_keys": 0,
            "data_fingerprint": "b" * 64,
            "counts": {name: 0 for name in columns if name.endswith("_count")},
            "null_counts": dict.fromkeys(columns, 0),
        },
    }


def test_the_completed_manifest_reads_the_window_from_the_fingerprinted_versions():
    manifest = serving.completed_manifest(gold_info(END))
    assert manifest.preview_end == END and manifest.week_start == KEY
    assert manifest.complete_days == DAYS and manifest.member_snapshot == END
    assert manifest.raw_through == END
    regular = serving.completed_manifest(gold_info(monday=KEY - timedelta(weeks=1)))
    assert regular.preview_end is None
    assert regular.member_snapshot == KEY - timedelta(days=1)
    # 미리 보기 증빙을 정기 주 마감(일요일)으로 읽으면 사본이 맞지 않아 멈춘다.
    info = gold_info(END)
    del info["source_versions"]["preview_week_end"]
    with pytest.raises(ValueError, match="회원 사본|마감 정보"):
        serving.completed_manifest(info)


def regular_publication(**changes):
    return {"publication_id": 1, "is_final": False, "source_versions": {}} | changes


def test_the_preview_never_overwrites_a_regular_week(monkeypatch):
    calls = []
    monkeypatch.setattr(job, "publication", lambda _lake, _monday: regular_publication())
    monkeypatch.setattr(job, "build_week", lambda *args: calls.append(args))
    with pytest.raises(SystemExit, match="정기 게시본"):
        job.run_preview(None, None, None, END)
    assert calls == []


def test_the_preview_builds_one_provisional_week_and_publishes_it(monkeypatch):
    found = regular_publication(source_versions={"preview_week_end": END.isoformat()})
    built, served = [], []
    monkeypatch.setattr(job, "publication", lambda _lake, monday: found | {"week": monday})
    monkeypatch.setattr(job, "build_week", lambda *args: built.append(args[3:]) or 5)
    monkeypatch.setattr(
        job.serving, "publish_completed", lambda _e, _l, info: served.append(info["week"]) or 5
    )
    made = job.run_preview(None, None, None, END)
    assert built == [(KEY, False, END)]
    assert served == [KEY]
    assert made == {f"{job.FACT}/dt={KEY}": 5, f"{serving.TABLE}/{KEY}": 5}

    def broken(*_args):
        raise ValueError("원천이 비었습니다: clean/users 2026-12-31")

    monkeypatch.setattr(job, "build_week", broken)
    with pytest.raises(SystemExit, match="미리 보기 게시를 멈췄습니다"):
        job.run_preview(None, None, None, END)


@pytest.fixture
def entry(monkeypatch):
    """main()의 외부 연결을 바꿔 어떤 경로로 갔는지만 본다."""
    seen = {}
    monkeypatch.setenv("ANALYTICS_DATABASE_URL", "sqlite://")
    monkeypatch.setenv("LAKE_DIR", "file:///lake")
    monkeypatch.setattr(job, "yesterday", lambda: END)
    monkeypatch.setattr(job, "create_engine", lambda _url: "engine")
    monkeypatch.setattr(job, "session", lambda _name: type("S", (), {"stop": lambda self: None})())
    monkeypatch.setattr(job, "Lake", lambda _spark, root: root)
    monkeypatch.setattr(job, "show", lambda *_: None)

    @contextmanager
    def recorded(_engine, name, day, *, backfill=False):
        seen["run"] = (name, day, backfill)
        yield {"rows": 0}

    monkeypatch.setattr(job, "recorded", recorded)
    monkeypatch.setattr(job, "run_day", lambda *a: seen.setdefault("run_day", a[3]) and {})
    monkeypatch.setattr(job, "run_preview", lambda *a: seen.setdefault("run_preview", a[3]) and {})

    def run(*argv):
        monkeypatch.setattr(sys, "argv", ["creator_weekly.py", *argv])
        job.main()
        return seen

    return run


def test_the_scheduled_run_is_unchanged_without_the_option(entry):
    seen = entry()
    assert seen == {"run": (job.JOB, END, False), "run_day": END}


def test_the_option_runs_only_the_preview_under_its_own_job_name(entry):
    seen = entry("--preview-week-end", "2026-12-31")
    assert seen == {"run": (job.PREVIEW_JOB, END, True), "run_preview": END}


def test_the_option_rejects_unfinished_days_and_the_date_option(entry):
    with pytest.raises(SystemExit, match="끝나지 않은 날"):
        entry("--preview-week-end", "2027-01-01")
    with pytest.raises(SystemExit):
        entry("--preview-week-end", "2026-12-31", "--date", "2026-12-30")


# 다른 MariaDB 시험(12월 주)과 병렬로 돌아도 겹치지 않는 주. 12-31 미리 보기와 같은 목요일 마감이다.
DB_END = date(2026, 11, 5)
DB_KEY = date(2026, 11, 2)


@pytest.fixture
def maria(monkeypatch):
    supplied = os.environ.get("CREATOR_TEST_ADMIN_URL")
    if not supplied:
        pytest.skip("격리 MariaDB 테스트 연결이 없습니다.")
    url = make_url(supplied)
    assert url.host in {"127.0.0.1", "localhost"} and url.database == "tmi"
    engine = create_engine(url, pool_pre_ping=True)
    monkeypatch.setattr(serving, "yesterday", lambda: DB_END)

    def clean():
        with engine.begin() as db:
            for table in ("creator_weekly", "creator_weekly_publications"):
                db.execute(
                    text(f"DELETE FROM tmi_admin.{table} WHERE week_start = :w"), {"w": DB_KEY}
                )
            db.execute(
                text("DELETE FROM tmi_admin.dq_check_runs WHERE partition_dt = :w"), {"w": DB_KEY}
            )
            db.execute(
                text("DELETE FROM tmi_admin.pipeline_runs WHERE job = :job AND partition_dt = :w"),
                {"job": serving.RUN_JOB, "w": DB_KEY},
            )

    clean()
    try:
        yield engine
    finally:
        clean()
        engine.dispose()


def published_row(engine):
    with engine.connect() as db:
        return db.execute(
            text(
                "SELECT publication_id, is_final, row_count, source_fingerprint "
                "FROM tmi_admin.creator_weekly_publications WHERE week_start = :w"
            ),
            {"w": DB_KEY},
        ).one()


def test_mariadb_takes_the_monday_key_and_a_later_final_replaces_the_preview(maria):
    """DB의 월요일 CHECK를 그대로 통과하고, 다음다음 월요일의 확정본(더 높은 번호)이 덮는다."""
    days = tuple(job.preview_days(DB_END))
    row = make_row(author=7, week=DB_KEY, lost_follower_count=None, history_week_count=1)
    rows = [row]
    manifest = make_manifest(
        rows,
        week=DB_KEY,
        complete_days=days,
        member_snapshot=DB_END,
        raw_through=DB_END,
        computed_at=datetime.combine(DB_END, datetime.min.time()) + timedelta(hours=21),
        preview_end=DB_END,
    )
    assert serving.publish_week(maria, manifest, rows) == 1
    assert serving.publish_week(maria, manifest, rows) == 0  # 같은 번호·지문은 다시 쓰지 않는다
    first = published_row(maria)
    assert (first.publication_id, first.is_final, first.row_count) == (1, 0, 1)
    with maria.connect() as db:
        net = db.scalar(
            text("SELECT follower_net FROM tmi_admin.creator_weekly WHERE week_start = :w"),
            {"w": DB_KEY},
        )
    assert net is None

    final_row = make_row(author=7, week=DB_KEY, final=True, history_week_count=1)
    final = make_manifest([final_row], week=DB_KEY, final=True, publication=2)
    later = DB_KEY + timedelta(days=13)
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(serving, "yesterday", lambda: later)
        assert serving.publish_week(maria, final, [final_row]) == 1
    second = published_row(maria)
    assert (second.publication_id, second.is_final) == (2, 1)
    assert second.source_fingerprint == final.source_fingerprint


# ---- Spark ----


def preview_lake(spark, store, end=END, users=True):
    """두 달력 주에 걸친 7일. 4는 100에 지난 주와 이번 주에 한 번씩 좋아요를 누른다."""
    rows = {
        ("reactions", date(2026, 12, 26)): [("like", True, 4, 100, at(date(2026, 12, 26)))],
        ("reactions", date(2026, 12, 29)): [
            ("like", True, 4, 100, at(date(2026, 12, 29))),
            ("like", True, 3, 100, at(date(2026, 12, 29))),
        ],
        ("post_changes", date(2026, 12, 29)): [("post.created", 100, 1, at(date(2026, 12, 29)))],
        ("post_exposures", date(2026, 12, 25)): [
            (3, "s3", 100, "home_latest", at(date(2026, 12, 25)))
        ],
    }
    for table, schema in SCHEMAS.items():
        for day in job.preview_days(end):
            frame = spark.createDataFrame(rows.get((table, day), []), schema)
            store.write(frame, f"clean/{table}", day)
    for day in job.preview_days(end):
        store.write(spark.createDataFrame([], job.COPY[0]), job.ACTIONS, day)
    store.write(spark.createDataFrame([(100, 1, "active")], POSTS), job.POSTS, end)
    follows = [(4, 1, at(date(2026, 12, 26))), (5, 1, at(end, 25))]  # 5는 마감 뒤
    store.write(spark.createDataFrame(follows, FOLLOWS), job.FOLLOWS, end)
    if users:
        members = [(n, "active", False) for n in range(1, 6)]
        store.write(spark.createDataFrame(members, USERS), job.USERS, end)


def test_the_preview_counts_the_window_under_one_key_without_sunday_copies(spark, store):
    preview_lake(spark, store)
    frame, quality = job.week(spark, store, KEY, END)
    found = by_author(frame)
    assert set(found) == {1}
    one = found[1]
    assert one["dt"] == KEY
    assert one["post_count"] == 1 and one["received_exposure_count"] == 1
    assert one["received_like_count"] == 2  # 주를 넘어 다시 누른 4는 한 번
    assert one["follower_count"] == 1 and one["lost_follower_count"] is None
    assert quality["DQ-CR02"] is True
    with pytest.raises(ValueError, match="월요일"):
        job.week(spark, store, END)


def test_the_preview_still_stops_without_the_end_day_member_copy(spark, store):
    preview_lake(spark, store, users=False)
    with pytest.raises(ValueError, match="clean/users 2026-12-31"):
        job.week(spark, store, KEY, END)
