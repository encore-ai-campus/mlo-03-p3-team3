import io

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool
from starlette.websockets import WebSocketDisconnect

from tests.helpers import ONE_DB, set_user, signed_up
from tests.posts.test_reactions import create
from tmi_sns.common.ratelimit import limiter
from tmi_sns.core.config import settings
from tmi_sns.db.base import Base
from tmi_sns.db.session import get_db
from tmi_sns.main import app
from tmi_sns.modules.chat.models import ChatMessageReaction


def direct(client, handle: str = "tester2") -> dict:
    response = client.post("/api/rooms", json={"kind": "direct", "handles": [handle]})
    assert response.status_code in (200, 201), response.text
    return response.json()


def send(client, room_id: int, body: str, request_id: str, **extra):
    return client.post(
        f"/api/rooms/{room_id}/messages",
        json={"client_request_id": request_id, "body": body, **extra},
    )


def test_direct_room_is_reused(auth_client, other_client):
    response = auth_client.post("/api/rooms", json={"kind": "direct", "handles": ["tester2"]})
    assert response.status_code == 201
    room = response.json()
    assert room["kind"] == "direct" and room["state"] == "joined"
    assert {m["user"]["handle"] for m in room["members"]} == {"tester1", "tester2"}

    again = other_client.post("/api/rooms", json={"kind": "direct", "handles": ["tester1"]})
    assert again.status_code == 200 and again.json()["id"] == room["id"]


def test_messages_get_sequence_and_unread(auth_client, other_client):
    room = direct(auth_client)
    first = send(auth_client, room["id"], "안녕", "req-1")
    assert first.status_code == 201
    assert first.json()["seq"] == 1 and first.json()["sender"]["handle"] == "tester1"
    send(auth_client, room["id"], "반가워", "req-2")

    [listed] = other_client.get("/api/rooms").json()["items"]
    assert listed["unread_count"] == 2 and listed["last_message"]["body"] == "반가워"
    assert auth_client.get("/api/rooms").json()["items"][0]["unread_count"] == 0

    assert other_client.post(f"/api/rooms/{room['id']}/read", json={"seq": 1}).status_code == 204
    assert other_client.get("/api/rooms").json()["items"][0]["unread_count"] == 1


def test_duplicate_request_id_returns_original(auth_client, other_client):
    room = direct(auth_client)
    first = send(auth_client, room["id"], "한 번만", "same-id").json()
    again = send(auth_client, room["id"], "한 번만", "same-id")
    assert again.status_code == 200 and again.json()["id"] == first["id"]
    assert auth_client.get(f"/api/rooms/{room['id']}").json()["last_seq"] == 1


def test_edit_and_delete_message_for_all_members(client, auth_client, other_client):
    room_id = direct(auth_client)["id"]
    history = f"/api/rooms/{room_id}/messages"
    original = send(auth_client, room_id, "오타", "edit-1").json()
    path = f"{history}/{original['id']}"
    assert client.patch(path, json={"body": "수정"}).status_code == 401
    assert client.delete(path).status_code == 401
    assert other_client.patch(path, json={"body": "수정"}).status_code == 403
    assert other_client.delete(path).status_code == 403
    for body in ("  ", "가" * 1001):
        assert auth_client.patch(path, json={"body": body}).status_code == 422

    with other_client.websocket_connect(f"/api/ws/rooms/{room_id}") as socket:
        assert socket.receive_json() == {"type": "ready"}
        for _ in range(2):
            edited = auth_client.patch(path, json={"body": " 수정 내용 "})
            assert edited.status_code == 200
            assert edited.json() == {**original, "body": "수정 내용"}
            assert socket.receive_json() == {
                "type": "message_changed",
                "room_id": room_id,
                "seq": 1,
            }
        assert other_client.get(history).json()["items"] == [edited.json()]
        assert other_client.get("/api/rooms").json()["items"][0]["last_message"] == edited.json()

        for _ in range(2):
            deleted = auth_client.delete(path)
            assert deleted.status_code == 200
            assert deleted.json() == {
                **original,
                "message_type": "deleted",
                "body": "삭제된 메시지예요.",
            }
            assert socket.receive_json()["type"] == "message_changed"
        assert other_client.get(history).json()["items"] == [deleted.json()]

    assert auth_client.patch(path, json={"body": "복원"}).status_code == 409
    retried = send(auth_client, room_id, "오타", "edit-1")
    assert retried.status_code == 200 and retried.json() == deleted.json()
    assert send(auth_client, room_id, "다음 메시지", "edit-2").json()["seq"] == 2


def _png() -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (4, 4)).save(buffer, format="PNG")
    return buffer.getvalue()


def test_messages_and_attachments_work_without_reactions_table(monkeypatch, tmp_path):
    db_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        execution_options=ONE_DB,
    )
    tables = [
        table for table in Base.metadata.sorted_tables if table != ChatMessageReaction.__table__
    ]
    Base.metadata.create_all(db_engine, tables=tables)

    def get_legacy_db():
        with Session(db_engine) as db:
            yield db

    monkeypatch.setitem(app.dependency_overrides, get_db, get_legacy_db)
    monkeypatch.setattr(settings, "cookie_secure", False)
    monkeypatch.setattr(settings, "chat_media_root", str(tmp_path))
    limiter.reset()
    try:
        with TestClient(app) as sender, TestClient(app) as recipient:
            signed_up(sender, "legacy_sender")
            signed_up(recipient, "legacy_recipient")
            room_id = direct(sender, "legacy_recipient")["id"]
            history = f"/api/rooms/{room_id}/messages"
            text = send(sender, room_id, "보존할 메시지", "legacy-text").json()
            path = f"{history}/{text['id']}"
            photo = sender.post(
                f"{history}/attachment",
                data={"client_request_id": "legacy-photo"},
                files={"file": ("photo.png", _png())},
            )
            assert photo.status_code == 201, photo.text

            page = recipient.get(history)
            assert page.status_code == 200 and page.json()["items"] == [text, photo.json()]
            assert recipient.get(f"{history}/{photo.json()['id']}/attachment").status_code == 200
            for response in (
                recipient.put(f"{path}/reaction", json={"reaction": "heart"}),
                recipient.delete(f"{path}/reaction"),
            ):
                assert response.status_code == 503
                assert response.json()["code"] == "CHAT_REACTIONS_UNAVAILABLE"
            assert sender.patch(path, json={"body": "수정"}).status_code == 200
            assert sender.delete(path).json()["message_type"] == "deleted"
    finally:
        limiter.reset()
        db_engine.dispose()


def test_room_members_can_change_one_reaction_and_see_each_others_counts(
    client, auth_client, other_client, new_client, engine
):
    room_id = direct(auth_client)["id"]
    message = send(auth_client, room_id, "공감", "reaction-1").json()
    history = f"/api/rooms/{room_id}/messages"
    path = f"{history}/{message['id']}"
    reaction = f"{path}/reaction"
    stranger = signed_up(new_client(), "stranger")
    assert client.put(reaction, json={"reaction": "heart"}).status_code == 401
    assert stranger.put(reaction, json={"reaction": "heart"}).status_code == 404
    assert other_client.put(reaction, json={"reaction": "unknown"}).status_code == 422

    with auth_client.websocket_connect(f"/api/ws/rooms/{room_id}") as socket:
        assert socket.receive_json()["type"] == "ready"
        for _ in range(2):
            result = other_client.put(reaction, json={"reaction": "heart"})
            assert result.json() == {
                "my_reaction": "heart",
                "reactions": [{"reaction": "heart", "count": 1}],
            }
            assert socket.receive_json()["type"] == "message_changed"

    assert auth_client.put(reaction, json={"reaction": "heart"}).json()["reactions"] == [
        {"reaction": "heart", "count": 2}
    ]
    assert other_client.put(reaction, json={"reaction": "like"}).json()["my_reaction"] == "like"
    assert auth_client.get(history).json()["items"][0]["my_reaction"] == "heart"
    assert other_client.get(history).json()["items"][0]["my_reaction"] == "like"
    assert auth_client.patch(path, json={"body": "수정"}).json()["my_reaction"] == "heart"
    for _ in range(2):
        assert other_client.delete(reaction).json() == {
            "my_reaction": None,
            "reactions": [{"reaction": "heart", "count": 1}],
        }
    assert auth_client.delete(path).json()["reactions"] == []
    assert other_client.put(reaction, json={"reaction": "heart"}).status_code == 404
    with Session(engine) as db:
        assert db.scalars(select(ChatMessageReaction)).all() == []


def _box(kind: bytes, content: bytes) -> bytes:
    return (len(content) + 8).to_bytes(4, "big") + kind + content


@pytest.mark.parametrize("kind", ["image", "video"])
def test_send_read_and_delete_attachment(
    client, auth_client, other_client, new_client, monkeypatch, tmp_path, kind
):
    monkeypatch.setattr(settings, "chat_media_root", str(tmp_path))
    origin = direct(auth_client)["id"]
    stranger = signed_up(new_client(), "stranger")
    other_room = direct(auth_client, "stranger")["id"]
    messages = f"/api/rooms/{origin}/messages"
    file = (
        _png()
        if kind == "image"
        else (_box(b"ftyp", b"isom\0\0\0\0") + _box(b"moov", b"metadata") + _box(b"mdat", b"media"))
    )
    form = {"client_request_id": "media-1", "body": " 설명 "}
    with other_client.websocket_connect(f"/api/ws/rooms/{origin}") as socket:
        assert socket.receive_json()["type"] == "ready"
        sent = auth_client.post(
            f"{messages}/attachment", data=form, files={"file": ("attachment", file)}
        )
        assert sent.status_code == 201, sent.text
        message = sent.json()
        assert socket.receive_json() == {"type": "message", **message}

    assert message["message_type"] == kind and message["body"] == "설명"
    assert other_client.get(messages).json()["items"] == [message]
    retry = auth_client.post(
        f"{messages}/attachment", data=form, files={"file": ("attachment", file)}
    )
    assert retry.status_code == 200 and retry.json() == message
    assert len(list((tmp_path / "chat").iterdir())) == 1

    path = f"{messages}/{message['id']}"
    download = f"{path}/attachment"
    assert client.get(download).status_code == 401
    assert stranger.get(download).status_code == 404
    assert (
        auth_client.get(f"/api/rooms/{other_room}/messages/{message['id']}/attachment").status_code
        == 404
    )
    rendition = other_client.get(download, headers={"Range": "bytes=0-3"})
    assert rendition.status_code == 206
    assert rendition.content == (b"RIFF" if kind == "image" else file[:4])
    assert rendition.headers["cache-control"] == "private, no-store"
    assert other_client.delete(path).status_code == 403

    removed = auth_client.delete(path)
    assert removed.status_code == 200 and removed.json()["ref_id"] is None
    assert removed.json()["message_type"] == "deleted"
    assert other_client.get(download).status_code == 404
    assert not list((tmp_path / "chat").iterdir())


def test_chat_rejects_invalid_attachments_and_shared_public_storage(
    auth_client, other_client, monkeypatch, tmp_path
):
    monkeypatch.setattr(settings, "chat_media_root", str(tmp_path))
    room_id = direct(auth_client)["id"]
    path = f"/api/rooms/{room_id}/messages/attachment"
    form = {"client_request_id": "invalid-1"}
    invalid = auth_client.post(
        path, data=form, files={"file": ("false.mp4", b"wrong", "video/mp4")}
    )
    assert invalid.status_code == 422
    assert (
        auth_client.post(
            path, data={"client_request_id": "not a valid id"}, files={"file": ("a.png", _png())}
        ).status_code
        == 422
    )
    monkeypatch.setattr(settings, "media_root", str(tmp_path))
    assert auth_client.post(path, data=form, files={"file": ("a.png", _png())}).status_code == 503
    assert other_client.get(f"/api/rooms/{room_id}/messages").json()["items"] == []


def test_delete_empty_room_removes_invites(client, auth_client, other_client):
    room = auth_client.post("/api/rooms", json={"kind": "group", "handles": ["tester2"]}).json()
    path = f"/api/rooms/{room['id']}"
    assert room["can_delete"] is True
    assert client.delete(path).status_code == 401
    assert other_client.get(path).json()["can_delete"] is False
    assert other_client.delete(path).status_code == 403
    assert other_client.post(f"{path}/accept").status_code == 204
    with other_client.websocket_connect(f"/api/ws/rooms/{room['id']}") as socket:
        assert socket.receive_json() == {"type": "ready"}
        assert auth_client.delete(path).status_code == 204
        assert socket.receive_json() == {"type": "room_deleted", "room_id": room["id"]}
    assert auth_client.delete(path).status_code == 404
    assert other_client.get(path).status_code == 404
    assert other_client.get("/api/rooms").json()["items"] == []
    assert other_client.get("/api/me/notifications").json()["items"] == []


def test_room_with_sent_messages_cannot_be_deleted(auth_client, other_client):
    room = direct(auth_client)
    path = f"/api/rooms/{room['id']}"
    assert other_client.delete(path).status_code == 403
    message = send(auth_client, room["id"], "안녕", "room-1").json()
    assert auth_client.delete(f"{path}/messages/{message['id']}").status_code == 200
    assert auth_client.get(path).json()["can_delete"] is False
    assert auth_client.delete(path).status_code == 409


def test_deleted_direct_room_can_be_created_again(auth_client, other_client):
    room = direct(auth_client)
    assert auth_client.delete(f"/api/rooms/{room['id']}").status_code == 204
    assert other_client.get("/api/rooms").json()["items"] == []
    reopened = auth_client.post("/api/rooms", json={"kind": "direct", "handles": ["tester2"]})
    assert reopened.status_code == 201
    assert reopened.json()["can_delete"] is True


def test_message_history_after_and_before_seq(auth_client, other_client):
    room = direct(auth_client)
    for n in range(5):
        send(auth_client, room["id"], f"메시지 {n}", f"req-{n}")

    latest = other_client.get(f"/api/rooms/{room['id']}/messages?limit=2").json()
    assert [m["seq"] for m in latest["items"]] == [4, 5] and latest["has_more"] is True
    older = other_client.get(f"/api/rooms/{room['id']}/messages?limit=2&before_seq=4").json()
    assert [m["seq"] for m in older["items"]] == [2, 3]
    missed = other_client.get(f"/api/rooms/{room['id']}/messages?after_seq=3").json()
    assert [m["seq"] for m in missed["items"]] == [4, 5] and missed["has_more"] is False


def test_outsider_cannot_read_room(new_client, auth_client, other_client):
    room = direct(auth_client)
    outsider = signed_up(new_client(), "tester3")
    assert outsider.get(f"/api/rooms/{room['id']}").status_code == 404
    assert outsider.get(f"/api/rooms/{room['id']}/messages").status_code == 404
    assert send(outsider, room["id"], "끼어들기", "x-1").status_code == 404


def test_group_invite_accept_leave(new_client, auth_client, other_client):
    third = signed_up(new_client(), "tester3")
    response = auth_client.post(
        "/api/rooms", json={"kind": "group", "title": " 동네 모임 ", "handles": ["tester2"]}
    )
    assert response.status_code == 201
    room = response.json()
    assert room["title"] == "동네 모임"

    # 초대받은 사람은 수락 전에는 대화를 못 본다.
    [invited] = other_client.get("/api/rooms").json()["items"]
    assert invited["state"] == "invited" and invited["last_message"] is None
    assert other_client.get(f"/api/rooms/{room['id']}/messages").status_code == 403
    assert other_client.get("/api/me/notifications").json()["items"][0]["type"] == "invite"

    assert other_client.post(f"/api/rooms/{room['id']}/accept").status_code == 204
    assert send(other_client, room["id"], "들어왔어요", "g-1").status_code == 201
    assert (
        auth_client.post(
            f"/api/rooms/{room['id']}/invites", json={"handles": ["tester3"]}
        ).status_code
        == 204
    )
    third.post(f"/api/rooms/{room['id']}/accept")
    messages = third.get(f"/api/rooms/{room['id']}/messages").json()["items"]
    assert "들어왔어요" in [message["body"] for message in messages]

    assert other_client.post(f"/api/rooms/{room['id']}/leave").status_code == 204
    assert other_client.get("/api/rooms").json()["items"] == []
    members = auth_client.get(f"/api/rooms/{room['id']}").json()["members"]
    assert {m["user"]["handle"] for m in members} == {"tester1", "tester3"}


def test_direct_room_rejects_invites_and_room_limit(new_client, auth_client, other_client):
    room = direct(auth_client)
    signed_up(new_client(), "tester3")
    response = auth_client.post(f"/api/rooms/{room['id']}/invites", json={"handles": ["tester3"]})
    assert response.status_code == 409

    handles = [f"member{n:02d}" for n in range(20)]
    response = auth_client.post("/api/rooms", json={"kind": "group", "handles": handles})
    assert response.status_code == 422


def test_block_prevents_rooms_and_messages(auth_client, other_client):
    room = direct(auth_client)
    auth_client.put("/api/users/tester2/block")
    assert send(other_client, room["id"], "보낼 수 없음", "b-1").status_code == 403
    assert auth_client.get("/api/rooms").json()["items"] == []
    assert (
        auth_client.post("/api/rooms", json={"kind": "group", "handles": ["tester2"]}).status_code
        == 403
    )


def test_left_partner_sees_room_again_on_new_message(auth_client, other_client):
    room = direct(auth_client)
    other_client.post(f"/api/rooms/{room['id']}/leave")
    assert other_client.get("/api/rooms").json()["items"] == []
    send(auth_client, room["id"], "다시 연락", "r-1")
    [back] = other_client.get("/api/rooms").json()["items"]
    assert back["id"] == room["id"] and back["last_message"]["body"] == "다시 연락"


def test_post_share_requires_visible_post(engine, auth_client, other_client):
    room = direct(auth_client)
    post_id = create(other_client)["id"]
    shared = send(auth_client, room["id"], "", "s-1", message_type="post_share", ref_id=post_id)
    assert shared.status_code == 201 and shared.json()["ref_id"] == post_id
    missing = send(auth_client, room["id"], "", "s-2", message_type="post_share", ref_id=999)
    assert missing.status_code == 404
    assert send(auth_client, room["id"], "  ", "s-3").status_code == 422


def test_suspended_user_cannot_send(engine, auth_client, other_client):
    from datetime import timedelta

    from tmi_sns.db.base import utcnow

    room = direct(auth_client)
    set_user(engine, "tester1", status="suspended", suspended_until=utcnow() + timedelta(days=1))
    assert send(auth_client, room["id"], "정지", "p-1").status_code == 403
    assert auth_client.get(f"/api/rooms/{room['id']}/messages").status_code == 200


# ---- WebSocket ----


def test_websocket_delivers_saved_message_to_room(auth_client, other_client):
    room = direct(auth_client)
    path = f"/api/ws/rooms/{room['id']}"
    with (
        auth_client.websocket_connect(path) as mine,
        other_client.websocket_connect(path) as theirs,
    ):
        for socket in (mine, theirs):
            assert socket.receive_json() == {"type": "ready"}
        mine.send_json({"type": "send", "client_request_id": "ws-1", "body": "실시간"})
        for socket in (mine, theirs):
            event = socket.receive_json()
            assert event["type"] == "message" and event["seq"] == 1 and event["body"] == "실시간"

        # 같은 요청 번호는 보낸 사람에게만 원래 메시지로 답한다.
        mine.send_json({"type": "send", "client_request_id": "ws-1", "body": "실시간"})
        assert mine.receive_json()["seq"] == 1

        mine.send_json({"type": "send", "client_request_id": "ws-2", "body": ""})
        assert mine.receive_json()["code"] == "VALIDATION_ERROR"
        mine.send_json({"type": "dance"})
        assert mine.receive_json()["code"] == "INVALID_MESSAGE"

        theirs.send_json({"type": "read", "seq": 1})
        assert theirs.receive_json() == {"type": "read", "seq": 1}
        # REST로 보낸 메시지도 연결된 사람에게 전달된다.
        send(other_client, room["id"], "REST에서", "rest-1")
        assert mine.receive_json()["body"] == "REST에서"
        assert theirs.receive_json()["body"] == "REST에서"

    assert other_client.get("/api/rooms").json()["items"][0]["unread_count"] == 0


def test_client_request_id_identifies_saved_messages(auth_client, other_client):
    """저장됐다는 답을 놓친 화면이 저장된 메시지를 요청 번호로 찾는다."""
    room = direct(auth_client)
    path = f"/api/rooms/{room['id']}/messages"
    with auth_client.websocket_connect(f"/api/ws/rooms/{room['id']}") as socket:
        assert socket.receive_json() == {"type": "ready"}
        socket.send_json({"type": "send", "client_request_id": "ws-1", "body": "하나"})
        assert socket.receive_json()["client_request_id"] == "ws-1"
    # 끊긴 뒤 같은 번호로 다시 보내도 처음 저장한 메시지로 답한다.
    again = send(auth_client, room["id"], "하나", "ws-1")
    assert again.status_code == 200 and again.json()["client_request_id"] == "ws-1"
    second = send(auth_client, room["id"], "둘", "rest-1").json()
    assert auth_client.delete(f"{path}/{second['id']}").status_code == 200

    items = auth_client.get(path, params={"after_seq": 0}).json()["items"]
    assert [(m["seq"], m["client_request_id"], m["message_type"]) for m in items] == [
        (1, "ws-1", "text"),
        (2, "rest-1", "deleted"),
    ]


def test_websocket_rejects_anonymous_outsider_and_foreign_origin(
    client, new_client, auth_client, other_client
):
    room = direct(auth_client)
    path = f"/api/ws/rooms/{room['id']}"
    outsider = signed_up(new_client(), "tester3")
    cases = [
        (client, {}, 4401),
        (outsider, {}, 4403),
        (auth_client, {"origin": "https://evil.example"}, 4403),
    ]
    for who, headers, code in cases:
        with who.websocket_connect(path, headers=headers) as socket:
            with pytest.raises(WebSocketDisconnect) as closed:
                socket.receive_json()
            assert closed.value.code == code


def test_websocket_closes_with_4503_when_db_unavailable(auth_client, other_client):
    from tmi_sns.core.errors import service_unavailable
    from tmi_sns.db.session import get_db
    from tmi_sns.main import app

    room = direct(auth_client)

    def broken_db():
        raise service_unavailable()
        yield  # pragma: no cover - 제너레이터 형태 유지

    app.dependency_overrides[get_db] = broken_db
    with auth_client.websocket_connect(f"/api/ws/rooms/{room['id']}") as socket:
        with pytest.raises(WebSocketDisconnect) as closed:
            socket.receive_json()
    assert closed.value.code == 4503
