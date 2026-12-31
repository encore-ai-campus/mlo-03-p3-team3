"""안전 관제 사건의 원천 연결과 조치 전 노출 집계."""

import sys
from datetime import date, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.pool import StaticPool

sys.path.insert(0, str(Path(__file__).resolve().parents[4] / "data-pipelines/transforms"))
import safety_daily as job  # noqa: E402

DAY = date(2026, 12, 29)


@pytest.fixture
def sources():
    engine = create_engine(
        "sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False}
    )
    with engine.begin() as db:
        for stmt in (
            "ATTACH ':memory:' AS tmi_admin",
            "ATTACH ':memory:' AS tmi",
            "CREATE TABLE tmi.posts(id, author_id)",
            "CREATE TABLE tmi.comments(id, author_id)",
            "CREATE TABLE tmi_admin.detection_policies(id, rule_code)",
            "CREATE TABLE tmi_admin.moderation_incidents(id, target_type, target_id, "
            "policy_id, source, severity, status, first_event_at, detected_at, hit_count)",
            "CREATE TABLE tmi_admin.moderation_actions(id, incident_id, reverts_action_id, "
            "created_at)",
            "CREATE TABLE tmi.reports(id, incident_id, reporter_id, reason_code, created_at)",
            "CREATE TABLE tmi.appeals(id, action_id, status, created_at, decided_at)",
            "INSERT INTO tmi.posts VALUES(2, 31)",
            "INSERT INTO tmi.comments VALUES(2, 42)",
            "INSERT INTO tmi_admin.moderation_incidents VALUES"
            "(1, 'comment', 2, NULL, 'report', NULL, 'actioned', NULL, '2026-12-28', 3)",
            "INSERT INTO tmi_admin.moderation_actions VALUES"
            "(5,1,9,'2026-12-28'), (9,1,NULL,'2026-12-29'), (8,1,NULL,'2026-12-30')",
        ):
            db.exec_driver_sql(stmt)
        db.exec_driver_sql(
            "CREATE TABLE tmi_admin.incident_summary(bucket_start, rule_code, severity, "
            "new_incidents, raw_hits, confirmed, false_positive, "
            "PRIMARY KEY(bucket_start, rule_code, severity))"
        )
    yield engine
    engine.dispose()


def test_snapshot_links_first_original_action_and_omits_free_text(sources):
    with sources.connect() as db:
        copies = {k: job.typed(db, *v) for k, v in job.COPIES.items()}
        (case,) = copies[job.INCIDENTS]
        assert case[3] == 42
        assert case[-2] == 9
        assert copies[job.APPEALS] == copies[job.REPORTS] == []


def test_summary_write_failure_rolls_back(sources):
    with sources.begin() as db:
        db.exec_driver_sql(
            "INSERT INTO tmi_admin.incident_summary VALUES "
            "('2026-12-28 15:00:00', 'N01', 'high', 1, 4, 1, 0)"
        )
        db.exec_driver_sql(
            "CREATE TRIGGER tmi_admin.reject_new BEFORE INSERT ON incident_summary "
            "BEGIN SELECT RAISE(ABORT, 'failed write'); END"
        )
    row = SimpleNamespace(
        dt=DAY,
        asDict=lambda: dict(
            rule_code="N01",
            severity="high",
            new_incidents=2,
            raw_hits=6,
            confirmed=1,
            false_positive=1,
        ),
    )
    with pytest.raises(IntegrityError, match="failed write"):
        job.replace_summary(sources, DAY, [row])
    with sources.connect() as db:
        result = db.exec_driver_sql(
            "SELECT new_incidents, raw_hits, confirmed, false_positive "
            "FROM tmi_admin.incident_summary"
        ).all()
    assert result == [(1, 4, 1, 0)]


@pytest.fixture(scope="module")
def spark():
    pytest.importorskip("pyspark")
    spark = job.session("test-safety-daily")
    yield spark
    spark.stop()


def test_safety_case_grain_and_cutoff(spark):
    cases = spark.sql("""
            SELECT id, 'post' AS target_type, 9 AS target_id, 3 AS hit_count,
                3 AS author_id, 2 AS policy_id,
                'report' AS source, 'N01' AS rule_code, 'high' AS severity, status,
                timestamp '2026-12-28 15:00:00' AS first_event_at,
                timestamp '2026-12-28 15:00:00' AS detected_at, action_id, actioned_at
            FROM VALUES (1, 'actioned', 4, timestamp '2026-12-28 15:00:01.250'),
                        (2, 'open', NULL, NULL) AS i(id, status, action_id, actioned_at)
        """)
    reports = spark.sql("""
            SELECT * FROM VALUES (2, 1, 7, 'spam', timestamp '2026-12-28 15:00:00'),
                                 (1, 1, 7, 'abuse', timestamp '2026-12-28 15:00:00')
            AS r(id, incident_id, reporter_id, reason_code, created_at)
        """)
    appeals = spark.sql("""
            SELECT 4 AS action_id, 'reversed' AS status,
                   timestamp '2026-12-29 01:00:00' AS created_at,
                   timestamp '2026-12-29 02:00:00' AS decided_at
        """)
    seen = spark.sql("""
            SELECT * FROM VALUES (9, 'a', 7, timestamp '2026-12-28 14:59:00'),
                                 (9, 'a', 7, timestamp '2026-12-28 14:59:00'),
                                 (9, 'b', 7, timestamp '2026-12-28 15:00:01'),
                                 (9, 'c', 8, timestamp '2026-12-28 15:00:01.250'),
                                 (9, 'd', 9, timestamp '2026-12-29 15:00:00')
            AS e(post_id, event_id, user_id, seen_at)
        """)
    clean = job.silver(cases, reports, appeals)
    fact = job.gold(clean, seen, DAY)
    assert not {"user_id", "reporter_id", "action_id"} & set(fact.columns)
    closed, pending = fact.orderBy("incident_id").collect()
    assert closed.dt == DAY and closed.action_delay_ms == 1250
    assert closed.final_label == "reversed" and closed.is_final
    assert (closed.report_count, closed.reporter_count, closed.reason_code) == (2, 1, "abuse")
    assert (closed.pre_action_exposure_count, closed.pre_action_viewer_count) == (2, 1)
    assert pending.report_count == 0 and pending.action_delay_ms is None
    assert not pending.is_final
    previous = spark.sql("""
        SELECT 1 AS incident_id, 9 AS target_id, 'post' AS target_type,
               timestamp '2026-12-28 15:00:01.250' AS actioned_at,
               10 AS pre_action_exposure_count, 6 AS pre_action_viewer_count
    """)
    kept = job.preserve_counts(fact, previous, date(2027, 7, 1))
    assert kept.where("incident_id = 1").first().pre_action_viewer_count == 6
    assert (pending.pre_action_exposure_count, pending.pre_action_viewer_count) == (3, 2)


def test_silver_uses_available_candidate_column_names(spark):
    incidents = spark.sql("""
        SELECT 1 AS id, 'post' AS object_type, 9 AS object_id, 3 AS creator_id,
               2 AS detection_policy_id, 'report' AS detection_source, 'N01' AS policy_code,
               'high' AS risk_level, 'actioned' AS incident_status,
               timestamp '2026-12-28 15:00:00' AS first_seen_at,
               timestamp '2026-12-28 15:00:00' AS created_at, 3 AS hits,
               5 AS moderation_action_id,
               timestamp '2026-12-28 15:00:01' AS action_at
    """)
    reports = spark.sql("""
        SELECT 7 AS report_id, 1 AS moderation_incident_id, 42 AS user_id, 'spam' AS reason,
               timestamp '2026-12-28 15:00:00' AS reported_at
    """)
    appeals = spark.sql("""
        SELECT 5 AS moderation_action_id, 'reversed' AS appeal_status,
               timestamp '2026-12-29 01:00:00' AS appealed_at,
               timestamp '2026-12-29 02:00:00' AS resolved_at
    """)

    (case,) = job.silver(incidents, reports, appeals).collect()

    assert case.incident_id == 1 and case.target_id == 9
    assert case.action_id == 5 and case.appeal_status == "reversed"
    assert case.report_count == case.reporter_count == 1
    assert case.reason_code == "spam"


def test_silver_fails_with_missing_required_candidate(spark):
    incidents = spark.sql("SELECT 1 AS id")

    with pytest.raises(SystemExit, match="Silver incidents 필수 후보 열이 없습니다"):
        job.silver(incidents, None, None)


class MemoryLake:
    """로컬 HDFS 대신 날짜별 Spark 프레임을 보관한다."""

    def __init__(self, spark):
        self.frames = {
            (job.EXPOSURES, DAY): spark.sql(
                "SELECT 2 AS post_id, 7 AS user_id, 'e' AS event_id, "
                "timestamp '2026-12-28 20:00:00' AS occurred_at"
            )
        }

    def has(self, table, day):
        return (table, day) in self.frames

    def write(self, frame, table, day):
        self.frames[table, day] = frame.localCheckpoint(eager=True)

    def read(self, table, days, merge=False):
        return self.frames[table, days[0]]

    def prune(self, table, day):
        pass


def test_batch_replay_to_admin(sources, spark, staff_client, engine, monkeypatch):
    from tests.helpers import set_user
    from tmi_admin.modules.admin.appeals import service

    with sources.begin() as db:
        for statement in (
            "INSERT INTO tmi_admin.detection_policies VALUES (1, 'N01')",
            "UPDATE tmi_admin.moderation_incidents SET target_type='post', policy_id=1, "
            "detected_at='2026-12-28 16:00:00'",
            "INSERT INTO tmi.appeals VALUES(1,9,'reversed','2026-12-29','2026-12-29 01:00:00')",
            "INSERT INTO tmi.reports VALUES(1,1,7,'spam','2026-12-28 16:00:00')",
            "CREATE TABLE tmi_admin.pipeline_runs(job, status, partition_dt)",
            "INSERT INTO tmi_admin.pipeline_runs VALUES('safety_daily','success','2026-12-29')",
        ):
            db.exec_driver_sql(statement)
    lake = MemoryLake(spark)
    monkeypatch.setattr(job, "require", lambda *_: None)  # DQ 조건은 test_silver.py가 검증한다.
    for _ in range(2):
        assert job.run_day(spark, lake, sources, DAY) == {job.CASES: 1, job.FACT: 1}
        row = lake.frames[job.FACT, DAY].first()
        assert row.report_count == row.pre_action_viewer_count == 1
        assert row.final_label == "reversed"

    def analytics(db, sql, **params):
        with sources.connect() as conn:
            return conn.execute(text(sql), params).mappings().all()

    monkeypatch.setattr(service, "analytics", analytics)
    monkeypatch.setattr(service, "utcnow", lambda: datetime(2026, 12, 30))
    set_user(engine, "tester1", role="operator")
    data = staff_client.get("/api/admin/quality").json()
    assert data["policies"] == {"N01": dict(incidents=1, hits=3, actioned=0, dismissed=1)}
    exposures = lake.frames.pop((job.EXPOSURES, DAY))
    with pytest.raises(SystemExit, match="실버"):
        job.run_day(spark, lake, sources, DAY)
    assert staff_client.get("/api/admin/quality").json() == data
    lake.frames = {(job.EXPOSURES, DAY): exposures}

    def refuse(*_):
        raise SystemExit("DQ-C04")

    monkeypatch.setattr(job, "require", refuse)
    with pytest.raises(SystemExit, match="DQ-C04"):
        job.run_day(spark, lake, sources, DAY)
    assert lake.has(job.INCIDENTS, DAY) and not lake.has(job.FACT, DAY)
