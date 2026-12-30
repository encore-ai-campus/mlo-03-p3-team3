"""#413 프로필 변경과 회원 검색용 Outbox 발행 경계."""

import json

import pytest
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from tests.events.test_publisher import publisher
from tests.helpers import set_user
from tmi_sns.core.config import settings
from tmi_sns.core.errors import AppError
from tmi_sns.modules.accounts.models import User
from tmi_sns.modules.events.models import EventOutbox
from tmi_sns.modules.social import service

EVENT = "account.nickname_changed"


def messages(engine):
    with Session(engine) as db:
        rows = db.scalars(
            select(EventOutbox).where(EventOutbox.event_type == EVENT).order_by(EventOutbox.id)
        )
        return [publisher.message(row) for row in rows]


def test_disabled(auth_client, engine, monkeypatch):
    monkeypatch.setattr(settings, "account_nickname_outbox_enabled", False)
    assert auth_client.patch("/api/me/profile", json={"nickname": "조각달"}).status_code == 200
    assert messages(engine) == []


def test_only_actual_changes_publish_user_id_in_order(auth_client, engine, monkeypatch):
    monkeypatch.setattr(settings, "account_nickname_outbox_enabled", True)
    for payload in (
        {"nickname": "  닉네임 tester1 "},
        {"bio": "소개"},
        {"avatar_media_id": None},
    ):
        assert auth_client.patch("/api/me/profile", json=payload).status_code == 200
    assert messages(engine) == []
    for nickname in ("조각달", "  조각달 ", "아침햇살"):
        response = auth_client.patch("/api/me/profile", json={"nickname": nickname, "bio": "소개"})
        assert response.status_code == 200
        assert response.json()["nickname"] == nickname.strip()
    with Session(engine) as db:
        uid = db.scalar(select(User.id).where(User.handle == "tester1"))
    first, last = messages(engine)
    for message in first, last:
        assert (message["topic"], message["key"]) == ("tmi.ops.recorded.v1", str(uid))
        body = json.loads(message["value"])
        assert (body["event_type"], body["schema_version"]) == (EVENT, 1)
        assert (body["aggregate_type"], body["aggregate_id"]) == ("user", uid)
        assert body["payload"] == {"user_id": uid}
    assert json.loads(first["value"])["event_seq"] < json.loads(last["value"])["event_seq"]


def test_rollback_reverts_both_rows(auth_client, engine, monkeypatch):
    monkeypatch.setattr(settings, "account_nickname_outbox_enabled", True)
    write = service.write_event

    def fail(db, *args):
        write(db, *args)
        db.flush()
        raise SQLAlchemyError()

    monkeypatch.setattr(service, "write_event", fail)
    assert auth_client.patch("/api/me/profile", json={"nickname": "조각달"}).status_code == 503
    assert messages(engine) == []
    assert auth_client.get("/api/users/tester1").json()["nickname"] == "닉네임 tester1"


def test_withdrawal_after_authentication_prevents_change(auth_client, engine, monkeypatch):
    monkeypatch.setattr(settings, "account_nickname_outbox_enabled", True)
    with Session(engine) as db:
        user = db.scalar(select(User).where(User.handle == "tester1"))
        set_user(engine, "tester1", status="withdrawn")
        with pytest.raises(AppError) as error:
            service.update_profile(db, user, {"nickname": "조각달"})
        assert error.value.status_code == 401
    assert messages(engine) == []
