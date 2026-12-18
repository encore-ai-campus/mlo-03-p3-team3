import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.security import verify_password
from app.modules.accounts.models import User
from app.modules.moderation.models import Report
from app.modules.posts.models import Post
from tests.helpers import PASSWORD


def test_seed_is_repeatable(engine):
    from scripts.seed_admin import seed

    with Session(engine) as db:
        assert seed(db, PASSWORD)
        assert not seed(db, "ignored")
        user = db.scalar(select(User).where(User.handle == "admin"))
        assert user.role == "admin" and verify_password(PASSWORD, user.password_hash)
        assert db.scalar(select(func.count(Post.id))) == 5000
        assert db.scalar(select(func.count(Report.id))) == 200


def test_seed_does_not_promote_existing_member(engine):
    from scripts.seed_admin import seed

    with Session(engine) as db:
        db.add(User(email="other@example.test", handle="admin", password_hash="unused"))
        db.commit()
        with pytest.raises(ValueError):
            seed(db, PASSWORD)
        assert db.scalar(select(User.role)) == "member"


def test_seed_rejects_other_databases():
    from scripts.seed_admin import is_local

    assert not is_local("mysql+pymysql://sns_user@remote:3306/sns_dev")
    assert not is_local("mysql+pymysql://sns_user@db:3306/production")
