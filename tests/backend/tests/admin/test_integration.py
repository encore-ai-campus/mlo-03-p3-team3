"""공용 인증부터 신고 조치·감사 기록·로그아웃까지 같은 세션으로 검증한다."""

from uuid import uuid4

from sqlalchemy.orm import Session

from tests.helpers import PASSWORD
from tmi_admin.core.config import settings as admin_settings
from tmi_admin.tools.seed_admin import EMAIL, seed


def verify_workflow(client, sns_client, password):
    assert client.get("/api/admin/access").status_code == 401
    login = client.post("/api/auth/login", json={"email": EMAIL, "password": password})
    assert login.status_code == 200 and login.json()["role"] == "admin"
    sections = client.get("/api/admin/access").json()["sections"]
    expected = {"overview", "users", "posts", "reports", "audit", "statistics"}
    if admin_settings.creator_growth_enabled:
        expected.add("creators")
    assert set(sections) == expected
    assert len(client.get("/api/admin/stats/posts?days=7").json()["series"]) == 7
    metrics = client.get("/api/admin/overview").json()["metrics"]
    assert metrics["pending"] > 0
    from datetime import UTC, datetime, timedelta

    end = datetime.now(UTC)
    params = {
        "from": (end - timedelta(days=7)).isoformat(),
        "to": end.isoformat(),
        "granularity": "day",
    }
    counts = client.get("/api/admin/queue-counts").json()
    assert counts["reports"] == metrics["pending"]
    for name in ("dashboard", "members", "content", "keywords", "retention"):
        assert client.get("/api/admin/" + name, params=params).status_code == 200, name
    for metric in ("joins", "posts", "comments", "retention", "traffic", "search"):
        csv = client.get(f"/api/admin/stats/{metric}/export", params=params)
        assert csv.status_code == 200 and csv.content.startswith(b"\xef\xbb\xbf")
        assert "@demo.test" not in csv.text and "시연 러닝" not in csv.text
    for name in ("incidents", "policies", "quality", "appeals"):
        assert client.get("/api/admin/" + name).status_code == 200, name
    # 기존 정책이 없는 초기 Compose에서만 임시 규칙으로 중복 검사와 감사 이력을 확인한다.
    if not client.get("/api/admin/policies").json()["items"]:
        rule = dict(
            rule_code="M02",
            base_version=0,
            target="post",
            threshold=1,
            window_seconds=86400,
            severity="medium",
            terms=["서울숲에서 만난 오후 · 4991"],
            active=True,
            reason="개인용 시연 데이터 검사",
        )
        saved = client.post("/api/admin/policies", json=rule)
        assert saved.status_code == 201
        assert client.post("/api/admin/policies", json=rule).status_code == 409
        scan = client.post("/api/admin/detection/scans")
        assert scan.status_code == 200 and scan.json()["policies"] == 1
        assert client.post("/api/admin/detection/scans").json()["created"] == 0
        assert client.get("/api/admin/audit?action=policy").json()["items"]
    reports = client.get("/api/admin/reports?status=received").json()["items"]
    report = next(row for row in reports if row["incident_id"])
    incident_id = report["incident_id"]
    post_id = report["target_id"]
    path = f"/api/admin/incidents/{incident_id}"
    assert client.get(path).json()["content_preview"]["masked"]
    assigned = client.patch(path, json={"assignee": "me", "status": "in_review"})
    assert assigned.json()["mine"]
    preview = client.get(path + "?reveal=true").json()["content_preview"]
    assert not preview["masked"] and preview["content"]
    body = {
        "incident_id": incident_id,
        "target_id": post_id,
        "target_type": "post",
        "action_type": "hide",
        "reason": "로컬 통합 시나리오",
    }
    headers = {"Idempotency-Key": str(uuid4())}
    result = client.post("/api/admin/actions", json=body, headers=headers)
    assert result.status_code == 201
    assert client.post("/api/admin/actions", json=body, headers=headers).json() == result.json()
    assert sns_client.get(f"/api/posts/{post_id}").status_code == 404
    assert client.get(path).json()["status"] == "actioned"
    assert client.get("/api/admin/overview").json()["metrics"]["pending"] == metrics["pending"] - 1
    assert client.get("/api/admin/queue-counts").json()["reports"] == metrics["pending"] - 1
    log = client.get(
        f"/api/admin/audit?actor=admin&action=hide&target_type=post&target_id={post_id}"
    )
    entry = log.json()["items"][0]
    assert entry["after_state"] == "hidden" and entry["reason"] == body["reason"]
    assert entry["request_id"]
    assert client.post("/api/auth/logout").status_code == 204
    assert client.get("/api/admin/audit").status_code == 401


def test_admin_workflow(admin_client, client, engine):
    with Session(engine) as db:
        assert seed(db, PASSWORD)
    verify_workflow(admin_client, client, PASSWORD)


def check_local_compose():
    """개인용 Compose에서 각 요청의 커밋을 SAVEPOINT에 한정한다."""
    from getpass import getpass
    from pathlib import Path

    from fastapi.testclient import TestClient
    from sqlalchemy import inspect

    from tmi_admin.core.config import settings
    from tmi_admin.db.base import Base
    from tmi_admin.db.session import engine, get_db
    from tmi_admin.main import app
    from tmi_admin.tools.seed_admin import is_local
    from tmi_sns.db.base import Base as SnsBase
    from tmi_sns.db.session import get_db as get_sns_db
    from tmi_sns.main import app as sns_app

    if (
        engine is None
        or not Path("/.dockerenv").exists()
        or not is_local(settings.database_url)
        or settings.cookie_secure
    ):
        raise SystemExit("개인용 Compose의 tmi에서 실행하세요.")
    if not __debug__:
        raise SystemExit("검증에는 기본 Python 실행 모드가 필요합니다.")
    # SQLite에서 드러나지 않는 설치 SQL과 ORM의 컬럼 불일치를 먼저 확인한다.
    inspector = inspect(engine)
    for metadata in (Base.metadata, SnsBase.metadata):
        for table in metadata.tables.values():
            columns = {
                c["name"]: c["nullable"]
                for c in inspector.get_columns(table.name, schema=table.schema)
            }
            assert columns == {c.name: c.nullable for c in table.columns}, table.name
    password = getpass("로컬 관리자 비밀번호: ")
    with engine.connect() as connection:
        outer = connection.begin()

        def local_session():
            with Session(bind=connection, join_transaction_mode="create_savepoint") as session:
                yield session

        app.dependency_overrides[get_db] = local_session
        sns_app.dependency_overrides[get_sns_db] = local_session
        try:
            with TestClient(app) as client, TestClient(sns_app) as sns_client:
                verify_workflow(client, sns_client, password)
        finally:
            app.dependency_overrides.pop(get_db)
            sns_app.dependency_overrides.pop(get_sns_db)
            outer.rollback()
    print("관리자 통합 시나리오 통과 · 검증 트랜잭션 롤백 완료")


if __name__ == "__main__":
    check_local_compose()
