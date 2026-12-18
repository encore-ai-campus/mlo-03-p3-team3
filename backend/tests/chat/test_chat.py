import pytest
from starlette.websockets import WebSocketDisconnect

from tests.helpers import set_user, signed_up
from tests.posts.test_reactions import create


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
    assert third.get(f"/api/rooms/{room['id']}/messages").json()["items"][0]["body"] == "들어왔어요"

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

    from app.db.base import utcnow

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
    from app.core.errors import service_unavailable
    from app.db.session import get_db
    from app.main import app

    room = direct(auth_client)

    def broken_db():
        raise service_unavailable()
        yield  # pragma: no cover - 제너레이터 형태 유지

    app.dependency_overrides[get_db] = broken_db
    with auth_client.websocket_connect(f"/api/ws/rooms/{room['id']}") as socket:
        with pytest.raises(WebSocketDisconnect) as closed:
            socket.receive_json()
    assert closed.value.code == 4503
