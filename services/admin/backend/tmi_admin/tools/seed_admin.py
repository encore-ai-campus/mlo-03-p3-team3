"""팀 로컬 Compose 내부에서 명시적으로 실행하는 시연용 데이터 생성기."""

import os
import secrets
from datetime import timedelta
from getpass import getpass
from pathlib import Path
from uuid import uuid4

from sqlalchemy import insert, or_, select
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from tmi_admin.core.config import settings
from tmi_admin.core.security import hash_password
from tmi_admin.db.base import utcnow
from tmi_admin.db.session import engine
from tmi_admin.modules.accounts.models import Profile, User
from tmi_admin.modules.admin.models import AuditLog
from tmi_admin.modules.moderation.models import Action, Incident, Report
from tmi_admin.modules.posts.models import Post

EMAIL = "admin@demo.test"
NAMES = ("하늘", "다온", "지우", "봄날", "달빛", "서윤", "민준", "바다", "연두", "소담")
TITLES = (
    "서울숲에서 만난 오후",
    "이번 주 읽은 책",
    "오늘의 플레이리스트",
    "주말 러닝 기록",
    "골목길 카페 산책",
    "오래된 필름 사진",
    "작은 화분의 새잎",
    "퇴근 후의 한강",
    "아침을 여는 커피",
    "동네 산책 코스 추천",
)
REASONS = ("spam", "abuse", "hate", "privacy", "etc")


def is_local(url: str) -> bool:
    db = make_url(url)
    return (
        os.getenv("TMI_LOCAL_COMPOSE") == "1"
        and db.drivername == "mysql+pymysql"
        and db.host == "db"
        and db.port == 3306
        and db.database == "tmi"
        and db.username == "sns_user"
        and not db.query.keys() - {"charset"}
    )


def seed(db: Session, password: str) -> bool:
    existing = db.scalars(
        select(User).where(or_(User.email == EMAIL, User.handle == "admin"))
    ).all()
    if existing:
        if (
            len(existing) == 1
            and existing[0].role == "admin"
            and existing[0].email == EMAIL
            and existing[0].handle == "admin"
        ):
            return False
        raise ValueError("기존 계정과 충돌하여 생성을 중단했습니다.")
    if not password:
        raise ValueError("시연 비밀번호가 필요합니다.")
    now = utcnow()
    admin = User(
        handle="admin",
        email=EMAIL,
        role="admin",
        password_hash=hash_password(password),
        profile=Profile(nickname="운영 관리자"),
    )
    db.add(admin)
    # 시연용 일반 회원은 로그인에 사용할 수 없는 무작위 비밀번호를 쓴다.
    locked = hash_password(secrets.token_urlsafe(48))
    members = []
    for i in range(1000):
        name = f"demo_{i:04}"
        created = now - timedelta(minutes=(i * i * 17 + i * 97) % 43200)
        member = User(
            handle=name,
            email=f"{name}@demo.test",
            password_hash=locked,
            profile=Profile(nickname=f"{NAMES[i % 10]} {i:03}"),
            created_at=created,
        )
        members.append(member)
    for role in ("operator_1", "operator_2", "analyst"):
        db.add(
            User(
                handle=role,
                email=f"{role}@demo.test",
                role=role.split("_")[0],
                password_hash=locked,
                profile=Profile(nickname=role),
            )
        )
    db.add_all(members)
    db.flush()
    posts = []
    for i in range(5000):
        author = members[i % 1000]
        created = author.created_at + (now - author.created_at) * ((i % 17) / 18)
        posts.append(
            Post(
                author_id=author.id,
                title=f"{TITLES[i % 10]} · {i + 1}",
                content=f"{author.profile.nickname}의 로컬 시연용 게시글입니다.",
                created_at=created,
            )
        )
    db.add_all(posts)
    db.flush()
    logs = []
    for i, post in enumerate(posts[1:201]):
        reported = post.created_at + (now - post.created_at) / 2
        resolved = i >= 100
        when = reported + (now - reported) / 2 if resolved else None
        status = "dismissed" if resolved else "open"
        incident = Incident(
            target_type="post",
            target_id=post.id,
            detected_at=reported,
            assignee_id=admin.id if resolved else None,
            status=status,
            resolved_at=when,
        )
        db.add(incident)
        db.flush()
        db.add(
            Report(
                reporter_id=members[(i + 20) % 1000].id,
                target_type="post",
                target_id=post.id,
                reason_code=REASONS[i % 5],
                incident_id=incident.id,
                created_at=reported,
                status="dismissed" if resolved else "received",
                resolved_at=when,
            )
        )
        if resolved:
            reason = "시연용 검토 완료"
            db.add(
                Action(
                    incident_id=incident.id,
                    operator_id=admin.id,
                    action_type="dismiss",
                    target_type="incident",
                    target_id=incident.id,
                    reason=reason,
                    idempotency_key=str(uuid4()),
                    created_at=when,
                )
            )
            logs.append(
                dict(
                    actor_id=admin.id,
                    action="dismiss",
                    target_type="incident",
                    target_id=incident.id,
                    before_state="in_review",
                    after_state=status,
                    reason=reason,
                    request_id=str(uuid4()),
                    created_at=when,
                )
            )
    db.execute(insert(AuditLog), logs)
    db.commit()
    return True


if __name__ == "__main__":
    if (
        engine is None
        or not Path("/.dockerenv").exists()
        or settings.cookie_secure
        or not is_local(settings.database_url)
    ):
        raise SystemExit("로컬 Compose backend의 tmi에서만 실행하세요.")
    with Session(engine) as db:
        created = seed(db, getpass("로컬 관리자 비밀번호: "))
        print(
            "시연 계정과 데이터를 생성했습니다."
            if created
            else "이미 생성되어 변경하지 않았습니다."
        )
