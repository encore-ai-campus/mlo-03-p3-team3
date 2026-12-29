"""그룹 대화의 초대·참여·나가기 안내."""

import pytest

from tests.chat.test_chat import direct, send
from tests.helpers import signed_up
from tests.posts.test_events import logged


def create_group(client, *handles: str) -> str:
    room = client.post("/api/rooms", json={"kind": "group", "handles": list(handles)})
    assert room.status_code == 201, room.text
    return f"/api/rooms/{room.json()['id']}"


@pytest.fixture
def group(auth_client, other_client) -> str:
    return create_group(auth_client, "tester2")


def notices(client, path: str) -> list[tuple[str, str, str]]:
    items = client.get(f"{path}/messages").json()["items"]
    return [
        (item["message_type"], item["sender"]["handle"], item["body"])
        for item in items
        if item["message_type"] != "text"
    ]


def nickname(client) -> str:
    return client.get("/api/auth/me").json()["nickname"]


def test_group_keeps_who_invited_joined_and_left(new_client, auth_client, other_client):
    third = signed_up(new_client(), "tester3")
    second_name, third_name = nickname(other_client), nickname(third)
    path = create_group(auth_client, "tester2", "tester3")
    for _ in range(2):  # 다시 수락해도 안내는 늘지 않는다.
        other_client.post(f"{path}/accept")
    other_client.post(f"{path}/leave")
    auth_client.post(f"{path}/invites", json={"handles": ["tester2", "tester3"]})

    assert notices(auth_client, path) == [
        ("invited", "tester1", f"{second_name}님, {third_name}님을 초대했어요."),
        ("joined", "tester2", "대화에 참여했어요."),
        ("left", "tester2", "대화에서 나갔어요."),
        # 이미 초대받은 회원은 다시 적지 않는다.
        ("invited", "tester1", f"{second_name}님을 초대했어요."),
    ]


def test_many_invites_are_shortened(new_client, auth_client):
    names = [nickname(signed_up(new_client(), f"guest{n}")) for n in range(5)]
    path = create_group(auth_client, *[f"guest{n}" for n in range(5)])
    [(_, _, body)] = notices(auth_client, path)
    assert body == f"{names[0]}님, {names[1]}님, {names[2]}님 외 2명을 초대했어요."


def test_declining_and_direct_rooms_leave_no_notice(auth_client, other_client, group):
    other_client.post(f"{group}/leave")
    assert [kind for kind, *_ in notices(auth_client, group)] == ["invited"]

    path = f"/api/rooms/{direct(auth_client)['id']}"
    other_client.post(f"{path}/leave")
    assert notices(auth_client, path) == []


def test_notices_are_not_unread_and_do_not_block_room_delete(auth_client, other_client, group):
    other_client.post(f"{group}/accept")
    [room] = auth_client.get("/api/rooms").json()["items"]
    assert (room["unread_count"], room["can_delete"]) == (0, True)
    assert room["last_message"]["message_type"] == "joined"

    room_id = room["id"]
    send(other_client, room_id, "안녕", "n-1")
    other_client.post(f"{group}/leave")
    [room] = auth_client.get("/api/rooms").json()["items"]
    assert (room["unread_count"], room["can_delete"]) == (1, False)
    assert auth_client.delete(group).status_code == 409


def test_blocked_member_is_not_named(auth_client, other_client, group):
    name = nickname(other_client)
    auth_client.put("/api/users/tester2/block")
    [(_, _, body)] = notices(auth_client, group)
    assert body == "알 수 없는 회원님을 초대했어요." and name not in body
    assert name not in auth_client.get("/api/rooms").json()["items"][0]["last_message"]["body"]


def test_room_with_only_notices_can_be_deleted(auth_client, other_client, group):
    other_client.post(f"{group}/accept")
    assert auth_client.delete(group).status_code == 204
    assert auth_client.get(group).status_code == 404


def test_notice_cannot_be_changed_or_answered(auth_client, group):
    [notice] = auth_client.get(f"{group}/messages").json()["items"]
    path = f"{group}/messages/{notice['id']}"
    assert auth_client.patch(path, json={"body": "고침"}).status_code == 404
    assert auth_client.delete(path).status_code == 404
    assert auth_client.put(f"{path}/reaction", json={"reaction": "heart"}).status_code == 404
    room_id = notice["room_id"]
    assert send(auth_client, room_id, "답장", "n-1", reply_to_id=notice["id"]).status_code == 404


def test_notices_are_not_sent_as_chat_events(auth_client, other_client, group, engine):
    other_client.post(f"{group}/accept")
    assert logged(engine, "message.") == []


def test_open_room_gets_notice_at_once(new_client, auth_client, other_client, group):
    signed_up(new_client(), "tester3")
    with auth_client.websocket_connect(f"/api/ws{group.removeprefix('/api')}") as socket:
        assert socket.receive_json() == {"type": "ready"}
        other_client.post(f"{group}/accept")
        assert socket.receive_json()["message_type"] == "joined"
        auth_client.post(f"{group}/invites", json={"handles": ["tester3"]})
        assert socket.receive_json()["message_type"] == "invited"
        other_client.post(f"{group}/leave")
        assert socket.receive_json()["message_type"] == "left"
