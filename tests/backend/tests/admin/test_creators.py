from datetime import date, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from tests.helpers import set_user
from tmi_admin.core.config import load_settings, settings
from tmi_admin.modules.accounts.models import User
from tmi_admin.modules.admin.creators import pagination, schemas, service
from tmi_admin.modules.admin.creators.models import CreatorPublication, CreatorReview, CreatorWeek
from tmi_admin.modules.admin.models import AuditLog

URL = "/api/admin/creators"
NOW = datetime(2026, 12, 30, 2)
WEEK = date(2026, 12, 21)
STAMP = "2026-12-30T02:00:00.000Z"
AUTHOR = 9007199254741091


@pytest.fixture(autouse=True)
def calendar(monkeypatch):
    class FixedTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return NOW.replace(tzinfo=schemas.KST)

    monkeypatch.setattr(schemas, "datetime", FixedTime)
    monkeypatch.setattr(settings, "creator_growth_enabled", True)


@pytest.fixture
def operator(engine, staff_client):
    set_user(engine, "tester1", role="operator")
    return staff_client


def publish(db, *, week=WEEK, number=1, final=True, count=1, warnings=None):
    db.merge(
        CreatorPublication(
            week_start=week,
            publication_id=number,
            metric_version="crg-1",
            is_final=final,
            computed_at=NOW,
            published_at=NOW,
            row_count=count,
            source_fingerprint="0" * 64,
            quality_warning=warnings or [],
        )
    )
    db.flush()


def weekly(db, author=AUTHOR, week=WEEK, **changes):
    values = dict(
        post_count=3,
        hidden_post_count=2,
        received_exposure_count=150,
        received_view_count=40,
        viewer_count=38,
        received_like_count=5,
        received_bookmark_count=1,
        received_comment_count=2,
        received_follow_count=3,
        lost_follower_count=1,
        follower_count=20,
        follower_net=2,
        engagement_rate=Decimal("0.0533"),
        engagement_change_ratio=Decimal("1.2500"),
        engagement_up_streak_weeks=2,
        active_week_count_8w=6,
        history_week_count=8,
        sanction_count=None,
        is_suspended=None,
        is_virtual=True,
    )
    values.update(changes)
    db.add(CreatorWeek(week_start=week, author_id=author, **values))


@pytest.fixture
def target(engine):
    with Session(engine) as db, db.begin():
        db.add(
            User(
                id=AUTHOR,
                email="author@example.test",
                password_hash="fixture",
                handle="sample_author",
                role="member",
                status="active",
            )
        )
        publish(db)
        weekly(db)


def payload(**changes):
    return dict(
        {
            "week_start": WEEK.isoformat(),
            "decision": "approved",
            "expected_publication_id": "1",
            "expected_review_id": None,
        },
        **changes,
    )


def submit(client, body=None, key=None, author=AUTHOR, **headers):
    return client.post(
        f"{URL}/{author}/reviews",
        json=body if body is not None else payload(),
        headers={"Idempotency-Key": key or str(uuid4()), **headers},
    )


def test_roles_and_no_store(admin_client, staff_client, engine, target, monkeypatch):
    for role, code in (
        ("member", 403),
        ("ad_manager", 403),
        ("analyst", 200),
        ("operator", 200),
        ("admin", 200),
    ):
        set_user(engine, "tester1", role=role)
        for path in (URL, f"{URL}/{AUTHOR}", f"{URL}/reviews?author_id={AUTHOR}"):
            response = staff_client.get(path)
            assert response.status_code == code, response.text
            assert response.headers["Cache-Control"] == "no-store"
    assert admin_client.get(URL).status_code == 401
    set_user(engine, "tester1", role="analyst")
    assert submit(staff_client).status_code == 403
    set_user(engine, "tester1", role="admin", status="suspended")
    assert staff_client.get(URL).status_code == 403
    set_user(engine, "tester1", status="active")
    assert "creators" in staff_client.get("/api/admin/access").json()["sections"]
    monkeypatch.setattr(settings, "creator_growth_enabled", False)
    assert "creators" not in staff_client.get("/api/admin/access").json()["sections"]
    assert staff_client.get(URL).status_code == 404


def test_published_empty_unpublished_and_filter(operator, engine, monkeypatch):
    result = operator.get(URL).json()
    assert result["publication_state"] == "unpublished"
    assert result["summary"] is None
    assert result["applied_filters"] == {"min_active_weeks": 6, "hide_sanctioned": False}
    monkeypatch.setattr(settings, "creator_min_active_weeks", 0)
    assert operator.get(URL).json()["applied_filters"]["min_active_weeks"] == 0
    with Session(engine) as db, db.begin():
        publish(db, count=0, final=False)
    result = operator.get(URL).json()
    assert result["publication_state"] == "provisional"
    assert result["summary"] == dict.fromkeys(
        ["author_count", "candidate_count", "approved_count", "held_count"], 0
    )
    with Session(engine) as db, db.begin():
        publish(
            db,
            number=2,
            warnings=[
                {
                    "check_id": "DQ-CR03",
                    "severity": "warning",
                    "status": "fail",
                }
            ],
        )
        weekly(db)
    result = operator.get(URL, params={"min_active_weeks": 7}).json()
    assert result["items"] == [] and result["summary"]["author_count"] == 1
    assert result["quality_warning"]["checks"][0]["check_id"] == "DQ-CR03"
    result = operator.get(URL, params={"min_active_weeks": 0, "hide_sanctioned": "true"}).json()
    assert result["items"][0]["author_id"] == str(AUTHOR)
    assert result["items"][0]["engagement_rate"] == "0.0533"
    assert result["items"][0]["computed_at"] == STAMP


@pytest.mark.parametrize(
    ("sort", "ordered"),
    [
        ("consistency", [3, 2, 5, 4]),
        ("engagement_change", [2, 5, 3, 4]),
        ("follower_net", [2, 5, 3, 4]),
    ],
)
def test_page_anchors_filters_and_republish(operator, engine, sort, ordered):
    with Session(engine) as db, db.begin():
        publish(db, count=5)
        weekly(db, 2)
        weekly(
            db,
            3,
            lost_follower_count=4,
            follower_net=-1,
            engagement_change_ratio=Decimal("1"),
            engagement_up_streak_weeks=3,
        )
        weekly(
            db,
            4,
            lost_follower_count=None,
            follower_net=None,
            engagement_change_ratio=None,
            active_week_count_8w=5,
        )
        weekly(db, 5)
        weekly(db, 6, is_suspended=True)
    filters = {"sort": sort, "limit": 1, "min_active_weeks": 0, "hide_sanctioned": "true"}
    cursor = None
    for index, id_ in enumerate(ordered):
        response = operator.get(URL, params={**filters, **({"cursor": cursor} if cursor else {})})
        assert response.status_code == 200, response.text
        page = response.json()
        assert page["summary"]["candidate_count"] == 4
        assert page["items"][0]["author_id"] == str(id_)
        cursor = page["next_cursor"]
        if index == 0:
            first = cursor
    assert cursor is None
    assert (
        operator.get(URL, params={**filters, "cursor": first, "limit": 2}).json()["code"]
        == "INVALID_CURSOR"
    )
    with Session(engine) as db, db.begin():
        publish(db, number=2, count=5)
    assert (
        operator.get(URL, params={**filters, "cursor": first}).json()["code"]
        == "CREATOR_CURSOR_STALE"
    )


def test_detail_sparse_and_member_visibility(operator, engine, target):
    previous = WEEK - timedelta(weeks=1)
    with Session(engine) as db, db.begin():
        publish(db, week=previous, count=0, final=False)
    result = operator.get(f"{URL}/{AUTHOR}?weeks=3").json()
    assert result["from_week"] == (WEEK - timedelta(weeks=2)).isoformat()
    assert result["author_handle"] == "sample_author"
    assert result["author_nickname"] is None
    assert [row["publication_state"] for row in result["publications"]] == [
        "unpublished",
        "provisional",
        "final",
    ]
    assert len(result["weeks"]) == 1
    assert operator.get(f"{URL}/{AUTHOR}?until={previous}").json()["weeks"] == []
    assert operator.get(f"{URL}/{AUTHOR}?until=2000-01-03").status_code == 404
    with Session(engine) as db, db.begin():
        db.delete(db.get(User, AUTHOR))
    saved = operator.get(f"{URL}/{AUTHOR}").json()
    assert saved["author_handle"] is None and saved["weeks"][0]["author_handle"] is None


def test_invalid_input(operator, target):
    for path, code in (
        (f"{URL}?week=2026-12-22", "INVALID_CREATOR_REQUEST"),
        (f"{URL}?week=2026-12-28", "INVALID_CREATOR_REQUEST"),
        (f"{URL}?week=2026-12-21T00%3A00%3A00", "INVALID_CREATOR_REQUEST"),
        (f"{URL}?hide_sanctioned=1", "INVALID_CREATOR_REQUEST"),
        (f"{URL}?limit=51", "INVALID_CREATOR_REQUEST"),
        (f"{URL}?sort=other", "INVALID_CREATOR_REQUEST"),
        (f"{URL}?cursor=+", "INVALID_CURSOR"),
        (f"{URL}?cursor={'x' * 1025}", "INVALID_CURSOR"),
        (f"{URL}/reviews", "INVALID_CREATOR_REQUEST"),
        (f"{URL}/18446744073709551616", "INVALID_CREATOR_REQUEST"),
    ):
        response = operator.get(path)
        assert response.status_code == 422, response.text
        assert response.json()["code"] == code
    for body in (
        payload(decision="held", note="\u3000"),
        payload(expected_publication_id=1),
        payload(expected_review_id="00"),
        payload(note="가" * 501),
        payload(reviewer_id="123"),
        {"week_start": WEEK.isoformat(), "decision": "approved", "expected_publication_id": "1"},
    ):
        assert submit(operator, body).json()["code"] == "INVALID_CREATOR_REQUEST"
    assert submit(operator, key=str(uuid4()).upper()).status_code == 422
    assert submit(operator, Origin="https://outside.example").status_code == 403


def test_review_idempotency_audit_paging_and_stale(operator, engine, target, staff_other):
    key = str(uuid4())
    created = submit(operator, payload(decision="held", note="  확인 보류  "), key)
    assert created.status_code == 201, created.text
    first = created.json()
    assert first["is_current"] is True and first["note"] == "확인 보류"
    retry = submit(operator, payload(decision="held", note="확인 보류"), key)
    assert retry.status_code == 200 and retry.json() == first
    assert submit(operator, payload(), key).json()["code"] == "IDEMPOTENCY_CONFLICT"
    set_user(engine, "tester2", role="operator")
    assert (
        submit(staff_other, payload(decision="held", note="확인 보류"), key).json()["code"]
        == "IDEMPOTENCY_CONFLICT"
    )
    assert submit(operator).json()["code"] == "CREATOR_REVIEW_CHANGED"
    assert operator.get(URL).json()["summary"]["held_count"] == 1
    with Session(engine) as db, db.begin():
        publish(db, number=2)
    assert operator.get(URL).json()["items"][0]["review_state"] == "held"
    assert (
        submit(operator, payload(expected_review_id=first["id"])).json()["code"]
        == "CREATOR_PUBLICATION_CHANGED"
    )
    with Session(engine) as db, db.begin():
        publish(db, number=3)
        db.get(CreatorWeek, (WEEK, AUTHOR)).post_count = 5
    changed = operator.get(URL).json()
    assert changed["items"][0]["review_state"] == "stale"
    assert changed["summary"]["held_count"] == 0
    assert operator.get(f"{URL}/reviews?week={WEEK}").json()["items"][0]["is_current"] is False

    again = submit(operator, payload(expected_publication_id="3", expected_review_id=first["id"]))
    assert again.status_code == 201, again.text
    path = f"{URL}/reviews?author_id={AUTHOR}&limit=1"
    current = operator.get(path).json()
    assert current["items"][0]["is_current"]
    older = operator.get(path + "&cursor=" + current["next_cursor"]).json()
    assert older["items"][0]["id"] == first["id"] and not older["items"][0]["is_current"]

    set_user(engine, "tester2", role="analyst")
    public = staff_other.get(path).json()["items"][0]
    assert all(public[name] is None for name in ("note", "reviewer_id", "reviewer_label"))
    with Session(engine) as db:
        audit = db.scalars(
            select(AuditLog).where(AuditLog.action == "creator.review").order_by(AuditLog.id)
        ).all()
        assert len(audit) == 2
        assert audit[0].before_state == {}
        assert audit[1].before_state == audit[0].after_state
        assert audit[0].after_state["review_id"] == first["id"]
        assert "확인 보류" not in repr(audit[0].after_state) + audit[0].reason


def test_review_gate_and_audit_rollback(operator, engine, target, monkeypatch):
    with Session(engine) as db, db.begin():
        publish(db, final=False)
    assert submit(operator).json()["code"] == "CREATOR_WEEK_PROVISIONAL"
    previous = WEEK - timedelta(weeks=1)
    assert (
        submit(operator, payload(week_start=previous.isoformat())).json()["code"]
        == "CREATOR_WEEK_UNPUBLISHED"
    )
    with Session(engine) as db, db.begin():
        publish(db)

    def fail(*args):
        from tmi_admin.core.errors import service_unavailable

        raise service_unavailable()

    monkeypatch.setattr(service, "audit", fail)
    assert submit(operator).status_code == 503
    with Session(engine) as db:
        assert db.scalar(select(func.count()).select_from(CreatorReview)) == 0


def test_expired_cursor(operator, target, monkeypatch, engine):
    with Session(engine) as db, db.begin():
        publish(db, count=2)
        weekly(db, 1)
    cursor = operator.get(URL, params={"limit": 1}).json()["next_cursor"]
    now = pagination.time()
    monkeypatch.setattr(pagination, "time", lambda: now + pagination.MAX_AGE)
    assert operator.get(URL, params={"limit": 1, "cursor": cursor}).status_code == 409


def test_removed_author_keeps_history(operator, engine, target):
    created = submit(operator)
    assert created.status_code == 201, created.text
    with Session(engine) as db, db.begin():
        publish(db, number=2, count=0)
        db.delete(db.get(CreatorWeek, (WEEK, AUTHOR)))
    history = operator.get(f"{URL}/reviews?week={WEEK}").json()["items"]
    assert [row["decision"] for row in history] == ["approved"]
    assert history[0]["is_current"] is False
    body = payload(expected_publication_id="2", expected_review_id=created.json()["id"])
    assert submit(operator, body).status_code == 404


def test_disabled_by_default(monkeypatch):
    monkeypatch.delenv("CREATOR_GROWTH_ENABLED", raising=False)
    assert load_settings().creator_growth_enabled is False


def test_open_week_only_with_a_published_preview(operator, engine, target):
    """마감 전 이번 주(12-28)는 손 실행 미리 보기로 게시된 잠정 주일 때만 고를 수 있다."""
    open_week = WEEK + timedelta(weeks=1)
    week = open_week.isoformat()
    paths = (
        f"{URL}?week={week}",
        f"{URL}/{AUTHOR}?until={week}",
        f"{URL}/reviews?week={week}",
    )
    assert operator.get(URL).json()["preview_week"] is None
    for path in paths:
        assert operator.get(path).json()["code"] == "INVALID_CREATOR_REQUEST"
    assert submit(operator, payload(week_start=week)).json()["code"] == "INVALID_CREATOR_REQUEST"

    with Session(engine) as db, db.begin():
        publish(db, week=open_week, final=False)
        weekly(db, week=open_week, active_week_count_8w=1, history_week_count=1)
    assert operator.get(URL).json()["preview_week"] == week
    listed = operator.get(f"{URL}?week={week}&min_active_weeks=0").json()
    assert (listed["publication_state"], listed["preview_week"]) == ("provisional", week)
    assert [row["author_id"] for row in listed["items"]] == [str(AUTHOR)]
    assert operator.get(f"{URL}?week={week}").json()["summary"]["candidate_count"] == 0
    detail = operator.get(f"{URL}/{AUTHOR}?until={week}").json()
    assert [row["week_start"] for row in detail["weeks"]] == [WEEK.isoformat(), week]
    assert detail["publications"][-1]["publication_state"] == "provisional"
    assert operator.get(f"{URL}/reviews?week={week}").status_code == 200
    held = submit(operator, payload(week_start=week))
    assert (held.status_code, held.json()["code"]) == (409, "CREATOR_WEEK_PROVISIONAL")
    # 다음 주 월요일 이후는 게시 여부와 관계없이 예전처럼 거부한다.
    later = (open_week + timedelta(weeks=1)).isoformat()
    assert operator.get(f"{URL}?week={later}").json()["code"] == "INVALID_CREATOR_REQUEST"

    with Session(engine) as db, db.begin():
        publish(db, week=open_week, number=2, final=True)
    assert operator.get(URL).json()["preview_week"] is None
    assert operator.get(f"{URL}?week={week}").json()["code"] == "INVALID_CREATOR_REQUEST"
