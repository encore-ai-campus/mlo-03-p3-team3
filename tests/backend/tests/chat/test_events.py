"""채팅 메시지가 바뀔 때 남는 이벤트 (docs/design/event-log.md)."""

import pytest
from sqlalchemy import select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from tests.chat.test_chat import direct, send
from tests.chat.test_reply import png
from tests.posts.test_events import broken, logged, required_fields
from tests.posts.test_reactions import create
from tmi_sns.core.config import settings
from tmi_sns.modules.chat.models import ChatMessage, ChatRoom

WRITE_EVENT = "tmi_sns.modules.chat.events.write_event"


@pytest.fixture
def room_id(auth_client, other_client) -> int:
    return direct(auth_client)["id"]


def attach(client, room_id: int, request_id: str, body: str = ""):
    return client.post(
        f"/api/rooms/{room_id}/messages/attachment",
        data={"client_request_id": request_id, "body": body},
        files={"file": ("photo.png", png())},
    )


def types(engine) -> list[str]:
    return [event.event_type for event in logged(engine, "message.")]


def test_created_carries_whole_message(auth_client, other_client, room_id, engine):
    original = send(auth_client, room_id, "안녕 😀", "e-1").json()
    reply = send(other_client, room_id, "반가워", "e-2", reply_to_id=original["id"]).json()

    first, second = logged(engine, "message.")
    assert (first.event_type, first.schema_version) == ("message.created", 1)
    assert (first.aggregate_type, first.aggregate_id) == ("message", original["id"])
    with Session(engine) as session:
        sender_id = session.get(ChatMessage, original["id"]).sender_id
    assert first.payload == {
        "message_id": original["id"],
        "room_id": room_id,
        "seq": 1,
        "sender_id": sender_id,
        "message_type": "text",
        "body": "안녕 😀",
        "ref_id": None,
        "reply_to_id": None,
        "created_at": original["created_at"],
    }
    assert (second.payload["seq"], second.payload["reply_to_id"]) == (2, original["id"])
    assert second.payload["sender_id"] != sender_id
    assert second.payload["created_at"] == reply["created_at"]


def test_edit_then_unsend(auth_client, room_id, engine):
    message = send(auth_client, room_id, "처음", "e-1").json()
    path = f"/api/rooms/{room_id}/messages/{message['id']}"
    assert auth_client.patch(path, json={"body": "고침"}).status_code == 200
    for _ in range(2):  # 이미 취소한 메시지를 또 취소해도 이벤트는 늘지 않는다.
        assert auth_client.delete(path).status_code == 200

    events = logged(engine, "message.")
    assert [(e.event_type, e.payload["message_type"], e.payload["body"]) for e in events] == [
        ("message.created", "text", "처음"),
        ("message.updated", "text", "고침"),
        ("message.deleted", "deleted", None),
    ]
    assert {(e.payload["room_id"], e.payload["seq"]) for e in events} == {(room_id, 1)}


def test_attachment_and_shared_post_send_only_numbers(
    auth_client, room_id, engine, monkeypatch, tmp_path
):
    monkeypatch.setattr(settings, "chat_media_root", str(tmp_path))
    post = create(auth_client)
    shared = send(auth_client, room_id, "", "e-1", message_type="post_share", ref_id=post["id"])
    assert shared.status_code == 201, shared.text
    photo = attach(auth_client, room_id, "e-2", " 설명 ")
    assert photo.status_code == 201, photo.text
    path = f"/api/rooms/{room_id}/messages/{photo.json()['id']}"
    assert auth_client.delete(path).status_code == 200

    share, image, deleted = (event.payload for event in logged(engine, "message."))
    assert (share["message_type"], share["ref_id"]) == ("post_share", post["id"])
    assert (image["message_type"], image["body"]) == ("image", "설명")
    assert image["ref_id"] == photo.json()["ref_id"]
    assert (deleted["message_type"], deleted["body"], deleted["ref_id"]) == ("deleted", None, None)


def test_same_request_leaves_one_event(auth_client, room_id, engine, monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "chat_media_root", str(tmp_path))
    assert [send(auth_client, room_id, "한 번", "e-1").status_code for _ in range(3)] == [
        201,
        200,
        200,
    ]
    assert [attach(auth_client, room_id, "e-2").status_code for _ in range(2)] == [201, 200]
    assert types(engine) == ["message.created"] * 2


def test_websocket_send_leaves_same_event(auth_client, room_id, engine):
    with auth_client.websocket_connect(f"/api/ws/rooms/{room_id}") as socket:
        assert socket.receive_json()["type"] == "ready"
        socket.send_json({"type": "send", "client_request_id": "ws-1", "body": "소켓"})
        received = socket.receive_json()

    [event] = logged(engine, "message.")
    assert event.payload["message_id"] == received["id"] and event.payload["body"] == "소켓"


def test_reaction_and_read_leave_no_event(auth_client, other_client, room_id, engine):
    message = send(auth_client, room_id, "안녕", "e-1").json()
    path = f"/api/rooms/{room_id}/messages/{message['id']}/reaction"
    assert other_client.put(path, json={"reaction": "heart"}).status_code == 200
    assert other_client.post(f"/api/rooms/{room_id}/read", json={"seq": 1}).status_code == 204
    assert types(engine) == ["message.created"]


def test_events_match_contract_files(auth_client, room_id, engine):
    message = send(auth_client, room_id, "안녕", "e-1").json()
    path = f"/api/rooms/{room_id}/messages/{message['id']}"
    auth_client.patch(path, json={"body": "고침"})
    auth_client.delete(path)

    events = logged(engine, "message.")
    assert len(events) == 3
    for event in events:
        assert set(event.payload) == required_fields(event), event.event_type


def test_message_is_cancelled_when_event_fails(auth_client, room_id, engine, monkeypatch):
    message = send(auth_client, room_id, "처음", "e-1").json()
    path = f"/api/rooms/{room_id}/messages/{message['id']}"
    monkeypatch.setattr(WRITE_EVENT, broken)
    for request in (
        lambda: send(auth_client, room_id, "둘째", "e-2"),
        lambda: auth_client.patch(path, json={"body": "고침"}),
        lambda: auth_client.delete(path),
    ):
        with pytest.raises(RuntimeError):
            request()

    with Session(engine) as session:
        [saved] = session.scalars(select(ChatMessage)).all()
        assert (saved.message_type, saved.body) == ("text", "처음")
        assert session.get(ChatRoom, room_id).last_seq == 1
    assert types(engine) == ["message.created"]


def test_body_never_reaches_logs(auth_client, room_id, monkeypatch, caplog, capfd):
    """DB 오류에는 SQL과 값이 들어 있다. 로그에는 오류 종류만 남아야 한다."""

    def fail(db, event_type, aggregate_type, aggregate_id, payload, *args):
        raise OperationalError("INSERT", payload, Exception(payload["body"]))

    caplog.set_level("DEBUG")
    assert send(auth_client, room_id, "비밀 이야기", "e-1").status_code == 201
    monkeypatch.setattr(WRITE_EVENT, fail)
    assert send(auth_client, room_id, "비밀 이야기", "e-2").status_code == 503

    output = capfd.readouterr()
    assert "OperationalError" in caplog.text
    assert "비밀 이야기" not in caplog.text + output.out + output.err
