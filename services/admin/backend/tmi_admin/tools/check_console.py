"""개인용 관제 환경의 필수 테이블과 시연 데이터를 읽기 전용으로 확인한다."""

from sqlalchemy import inspect, text

from tmi_admin.core.config import settings
from tmi_admin.db.session import engine
from tmi_admin.tools.seed_admin import is_local

TABLES = {
    "tmi": {
        "users",
        "posts",
        "reports",
        "search_keywords",
    },
    "tmi_ads": {"advertisers", "ad_campaigns", "ad_creatives"},
    "tmi_admin": {"admin_audit_logs", "moderation_incidents"},
    "tmi_analytics": {
        "activity_hourly",
        "search_hourly",
        "content_hourly",
        "aggregation_freshness",
        "retention_cohort",
        "incident_summary",
    },
}


def check_tables(tables):
    for schema, expected in TABLES.items():
        missing = expected - set(tables.get(schema, []))
        if missing:
            raise RuntimeError(f"{schema} 누락 테이블 {', '.join(sorted(missing))}")


def main():
    if engine is None or not is_local(settings.database_url):
        raise SystemExit("개인용 Compose의 tmi에서 실행하세요.")
    with engine.connect() as db:
        inspector = inspect(db)
        check_tables({s: inspector.get_table_names(schema=s) for s in TABLES})
        for name in ("users", "posts", "reports"):
            count = db.scalar(text(f"SELECT COUNT(*) FROM tmi.{name}"))
            print(name, count)
        if not db.scalar(
            text(
                "SELECT COUNT(*) FROM tmi.users WHERE handle='admin' "
                "AND role='admin' AND status='active'"
            )
        ):
            raise SystemExit("활성 시연 관리자가 없습니다.")
        print("관제 테이블과 관리자 확인 완료")


if __name__ == "__main__":
    main()
