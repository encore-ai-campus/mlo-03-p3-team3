"""Gold 완료본과 MariaDB 게시 트랜잭션의 계약 검증."""

import os
import sys
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import date, datetime, timedelta
from decimal import Decimal
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from threading import Event
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, event, func, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from tmi_admin.core.errors import AppError
from tmi_admin.db.base import utcnow
from tmi_admin.modules.accounts.models import User
from tmi_admin.modules.admin.creators import schemas, service
from tmi_admin.modules.admin.creators.models import CreatorReview
from tmi_admin.modules.admin.models import AuditLog

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "data-pipelines/transforms"))
import creator_weekly_serving as serving  # noqa: E402

WEEK = date(2026, 12, 7)
CLOSED = date(2026, 12, 27)


def make_row(author=9007199254741091, week=WEEK, final=False, **values):
    result = dict.fromkeys(serving.REQUIRED_COUNTS, 0)
    result.update(
        {
            "dt": week,
            "author_id": author,
            "is_final": final,
            "follower_count": 1,
            "lost_follower_count": 3,
            "received_follow_count": 1,
            "is_virtual": True,
            "is_suspended": None,
            "sanction_count": None,
            "engagement_rate": None,
            "engagement_change_ratio": None,
            "engagement_up_streak_weeks": 0,
            "active_week_count_8w": 0,
            "history_week_count": 7,
        }
    )
    return result | values


def make_manifest(rows=(), week=WEEK, final=False, publication=1, **changes):
    days = tuple(week + timedelta(days=n) for n in range(7))
    raw_through = days[-1] + timedelta(days=7 if final else 0)
    manifest = serving.CompletedWeek(
        week_start=week,
        publication_id=publication,
        metric_version="crg-1",
        is_final=final,
        computed_at=datetime.combine(raw_through + timedelta(days=1), datetime.min.time()),
        row_count=len(rows),
        source_fingerprint="a" * 64,
        data_fingerprint="a" * 64,
        complete_days=days,
        member_snapshot=days[-1],
        raw_through=raw_through,
        checks={name: 0 for name in serving.CHECK_IDS},
        source_versions={"lake_daily": "41", "users": "7"},
    )
    manifest = replace(manifest, **changes)
    fingerprint = sha256()
    for row in rows:
        fingerprint.update(serving.encoded(row) + b"\n")
    manifest = replace(manifest, data_fingerprint=fingerprint.hexdigest())
    return replace(manifest, source_fingerprint=serving.source_fingerprint(manifest))


@pytest.fixture(autouse=True)
def clock(monkeypatch):
    monkeypatch.setattr(serving, "yesterday", lambda: CLOSED)
    for key, value in serving.DEFINITIONS.items():
        if key not in serving.CHECKS:
            monkeypatch.setitem(serving.CHECKS, key, value)


@pytest.mark.parametrize(
    ("value", "error"),
    [
        ({"publication_id": 0}, "완료본 형식"),
        ({"member_snapshot": date(2026, 12, 10)}, "회원 사본"),
        ({"complete_days": ()}, "필수 7일"),
        ({"checks": {"DQ-CR01": 0}}, "중요 품질"),
        ({"source_versions": {}}, "원천 버전"),
        ({"computed_at": datetime(2026, 12, 12)}, "마감 전"),
    ],
)
def test_ready_requires_complete_evidence(value, error):
    with pytest.raises(ValueError, match=error):
        serving.validate(replace(make_manifest(), **value), CLOSED)


def test_final_waits_for_the_whole_lateness_window():
    manifest = make_manifest(final=True)
    serving.validate(manifest, CLOSED)
    with pytest.raises(ValueError, match="지연 자료"):
        serving.validate(
            replace(manifest, raw_through=manifest.raw_through - timedelta(days=1)), CLOSED
        )
    with pytest.raises(ValueError, match="지연 자료"):
        serving.validate(manifest, manifest.raw_through - timedelta(days=1))
    with pytest.raises(ValueError, match="보존 범위"):
        serving.validate(manifest, manifest.week_start + timedelta(days=371))


@pytest.mark.parametrize(
    "changes",
    [
        {"follower_count": serving.MAX_SAFE_INT + 1},
        {"post_count": None},
        {"active_week_count_8w": 8},
        {"engagement_up_streak_weeks": 65536},
        {"received_exposure_count": 100, "engagement_rate": Decimal("0.12345")},
        {"received_exposure_count": 100, "engagement_rate": Decimal("1000")},
        {"received_exposure_count": 100, "engagement_rate": None},
        {"received_exposure_count": 99, "engagement_rate": Decimal("0")},
        {"is_virtual": 1},
        {"is_final": True},
    ],
)
def test_stage_rejects_precision_range_and_shape(changes):
    with pytest.raises(ValueError):
        serving.stage(make_manifest(), [make_row(**changes)], BytesIO())


def test_stage_matches_count_keys_decimal_and_fingerprint():
    row = make_row(received_exposure_count=100, engagement_rate=Decimal("0"))
    manifest = make_manifest([row])
    spool = BytesIO()
    serving.stage(manifest, [row], spool)
    [written] = serving.staged_rows(spool, WEEK)
    assert written["engagement_rate"] == Decimal("0.0000")
    assert written["follower_net"] == -2 and written["is_suspended"] is None
    with pytest.raises(ValueError, match="중복"):
        serving.stage(manifest, [row, row], BytesIO())
    with pytest.raises(ValueError, match="fingerprint"):
        serving.stage(manifest, [row | {"post_count": 5}], BytesIO())
    with pytest.raises(ValueError, match="행 수"):
        serving.stage(manifest, [], BytesIO())


def local_engine(variable, schema):
    supplied = os.environ.get(variable)
    if not supplied:
        pytest.skip("격리 MariaDB 테스트 연결이 없습니다.")
    url = make_url(supplied)
    assert url.host in {"127.0.0.1", "localhost"} and url.database == schema
    return create_engine(url, pool_pre_ping=True)


@pytest.fixture(scope="module")
def maria():
    owner = local_engine("CREATOR_TEST_ADMIN_URL", "tmi")
    loader = local_engine("CREATOR_TEST_LOADER_URL", "tmi_admin")
    with owner.connect() as db:
        assert db.scalar(text("SELECT VERSION()")).startswith("10.11.")
        assert db.scalar(text("SELECT COUNT(*) FROM tmi_admin.creator_weekly_publications")) == 0
    try:
        yield owner, loader
    finally:
        owner.dispose()
        loader.dispose()


def current(db, week=WEEK):
    return db.execute(
        text(
            "SELECT publication_id,is_final,row_count,quality_warning,published_at "
            "FROM tmi_admin.creator_weekly_publications WHERE week_start=:week"
        ),
        {"week": week},
    ).one()


def test_mariadb_whole_week_replacement_and_retry(maria):
    owner, loader = maria
    row = make_row()
    provisional = make_manifest([row])
    assert serving.publish_week(loader, provisional, [row]) == 1
    with owner.connect() as db:
        before = current(db)
        assert before[:3] == (1, 0, 1)
    assert serving.publish_week(loader, provisional, [row]) == 0
    with owner.connect() as db:
        assert current(db) == before
    with pytest.raises(ValueError, match="같은 게시 번호"):
        altered = row | {"post_count": 1}
        serving.publish_week(loader, make_manifest([altered]), [altered])

    replacement = make_row(9007199254741092, final=True)
    final = make_manifest(
        [replacement],
        publication=2,
        final=True,
        checks={**provisional.checks, "DQ-CR03": 0.02, "DQ-CR04": None},
    )
    waiting = Event()
    released = Event()

    def pause_after_delete(_conn, _cursor, stmt, _params, _context, _many):
        if stmt.startswith("DELETE FROM tmi_admin.creator_weekly "):
            waiting.set()
            assert released.wait(10)

    event.listen(loader, "after_cursor_execute", pause_after_delete)
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            pending = pool.submit(serving.publish_week, loader, final, [replacement])
            try:
                assert waiting.wait(10)
                with owner.connect() as db:
                    assert current(db) == before
                    assert (
                        db.scalar(
                            text(
                                "SELECT author_id FROM tmi_admin.creator_weekly "
                                "WHERE week_start=:week"
                            ),
                            {"week": WEEK},
                        )
                        == row["author_id"]
                    )
            finally:
                released.set()
            assert pending.result(timeout=10) == 1
    finally:
        event.remove(loader, "after_cursor_execute", pause_after_delete)
    with owner.connect() as db:
        after = current(db)
        assert after[:3] == (2, 1, 1)
        assert "DQ-CR03" in after.quality_warning and "DQ-CR04" in after.quality_warning
        assert (
            db.scalar(text("SELECT author_id FROM tmi_admin.creator_weekly"))
            == replacement["author_id"]
        )
    with pytest.raises(ValueError, match="더 높은 번호"):
        serving.publish_week(loader, provisional, [row])
    with pytest.raises(ValueError, match="잠정"):
        serving.publish_week(loader, make_manifest([row], publication=3), [row])

    def fail_write(_conn, _cursor, stmt, _params, _context, _many):
        if stmt.startswith("INSERT INTO tmi_admin.creator_weekly ("):
            raise RuntimeError("주간 쓰기 실패 fixture")

    event.listen(loader, "before_cursor_execute", fail_write)
    try:
        with pytest.raises(RuntimeError, match="주간 쓰기 실패"):
            serving.publish_week(loader, replace(final, publication_id=3), [replacement])
    finally:
        event.remove(loader, "before_cursor_execute", fail_write)
    with owner.connect() as db:
        assert current(db) == after
        assert db.scalar(text("SELECT COUNT(*) FROM tmi_admin.creator_weekly")) == 1
        assert (
            db.scalar(
                text(
                    "SELECT COUNT(*) FROM tmi_admin.pipeline_runs "
                    "WHERE job='creator_weekly_serving' AND status='failed'"
                )
            )
            >= 4
        )

    empty = make_manifest(week=WEEK + timedelta(weeks=1))
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = [pool.submit(serving.publish_week, loader, empty, []) for _ in range(2)]
        assert [result.result(timeout=10) for result in results] == [0, 0]
    with owner.connect() as db:
        assert current(db, empty.week_start)[:3] == (1, 0, 0)
        assert db.scalar(
            text(
                "SELECT last_event_at FROM tmi_admin.aggregation_freshness "
                "WHERE pipeline='creator_weekly'"
            )
        ) == datetime(2026, 12, 20, 15)
    assert (
        serving.publish_week(loader, make_manifest(week=WEEK, final=True, publication=3), []) == 0
    )
    with owner.connect() as db:
        assert db.scalar(
            text(
                "SELECT last_event_at FROM tmi_admin.aggregation_freshness "
                "WHERE pipeline='creator_weekly'"
            )
        ) == datetime(2026, 12, 20, 15)


def test_mariadb_review_races_and_audit_rollback(maria, monkeypatch):
    owner, loader = maria
    week = WEEK - timedelta(weeks=1)
    second_week = week - timedelta(weeks=1)
    suffix = uuid4().hex[:8]
    with Session(owner) as db, db.begin():
        actor = User(
            email=f"creator-operator-{suffix}@example.test",
            handle=f"operator_{suffix}",
            password_hash="fixture",
            role="operator",
            status="active",
            created_at=utcnow(),
            updated_at=utcnow(),
        )
        target = User(
            email=f"creator-target-{suffix}@example.test",
            handle=f"target_{suffix}",
            password_hash="fixture",
            role="member",
            status="active",
            created_at=utcnow(),
            updated_at=utcnow(),
        )
        db.add_all([actor, target])
        db.flush()
        actor_id, author_id = actor.id, target.id

    for day in (week, second_week):
        rows = [make_row(author_id, day, True)]
        assert serving.publish_week(loader, make_manifest(rows, week=day, final=True), rows) == 1

    def request_body(day, *, note=None, previous=None):
        return schemas.ReviewRequest(
            week_start=day.isoformat(),
            decision="approved",
            note=note,
            expected_publication_id="1",
            expected_review_id=previous,
        )

    def review(key, values):
        with Session(owner) as db:
            try:
                result, created = service.submit_review(
                    db, db.get(User, actor_id), author_id, values, key, CLOSED
                )
                return 201 if created else 200, result
            except AppError as exc:
                return exc.status_code, exc.code

    body = request_body(week)
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(review, str(uuid4()), body) for _ in range(2)]
        result = [future.result(timeout=10) for future in futures]
    assert sorted(code for code, _ in result) == [201, 409]
    first = next(row for code, row in result if code == 201)
    amendment = request_body(week, previous=first["id"])
    repeat_key = str(uuid4())
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(review, repeat_key, amendment) for _ in range(2)]
        replay = [future.result(timeout=10) for future in futures]
    assert sorted(code for code, _ in replay) == [200, 201]
    assert replay[0][1] == replay[1][1]

    global_key = str(uuid4())
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [
            pool.submit(review, global_key, request_body(week, previous=replay[0][1]["id"])),
            pool.submit(review, global_key, request_body(second_week)),
        ]
        global_result = [future.result(timeout=10) for future in futures]
    assert sorted(code for code, _ in global_result) == [201, 409]
    assert (409, "IDEMPOTENCY_CONFLICT") in global_result

    def audit_failure(*_args):
        raise AppError(503, "SERVICE_UNAVAILABLE", "fixture")

    monkeypatch.setattr(service, "audit", audit_failure)
    with Session(owner) as db:
        latest = db.scalar(
            select(func.max(CreatorReview.id)).where(CreatorReview.week_start == week)
        )
    assert review(str(uuid4()), request_body(week, previous=str(latest)))[0] == 503
    with Session(owner) as db:
        assert db.scalar(select(func.count()).select_from(CreatorReview)) == 3
        assert (
            db.scalar(
                select(func.count())
                .select_from(AuditLog)
                .where(AuditLog.action == "creator.review")
            )
            == 3
        )
    monkeypatch.setattr(serving, "yesterday", lambda: date(2028, 1, 1))
    assert serving.prune_weeks(loader) >= 2
    with Session(owner) as db:
        assert db.scalar(text("SELECT COUNT(*) FROM tmi_admin.creator_weekly_publications")) == 0
        assert db.scalar(select(func.count()).select_from(CreatorReview)) == 3
