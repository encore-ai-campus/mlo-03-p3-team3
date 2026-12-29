"""채팅 답장과 화남 공감 (#226)."""

import io

import pytest
from PIL import Image
from sqlalchemy import event

from tests.chat.test_chat import direct, send
from tests.helpers import set_user, signed_up
from tmi_sns.core.config import settings


def png() -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (20, 20), (10, 20, 30)).save(buffer, "PNG")
    return buffer.getvalue()


def items(api, room_id: int) -> list[dict]:
    return api.get(f"/api/rooms/{room_id}/messages").json()["items"]


@pytest.fixture
def room_id(auth_client, other_client) -> int:
    return direct(auth_client)["id"]


def test_reply_shows_original_to_everyone(auth_client, other_client, room_id):
    original = send(auth_client, room_id, "점심 뭐 먹지? " + "가" * 200, "r-1").json()
    assert original["reply_to"] is None
    with auth_client.websocket_connect(f"/api/ws/rooms/{room_id}") as socket:
        assert socket.receive_json()["type"] == "ready"
        reply = send(other_client, room_id, "국수", "r-2", reply_to_id=original["id"])
        assert reply.status_code == 201, reply.text
        assert socket.receive_json() == {"type": "message", **reply.json()}
    preview = reply.json()["reply_to"]
    assert preview == {
        "id": original["id"],
        "seq": 1,
        "sender": original["sender"],
        "message_type": "text",
        "body": original["body"][:100],
        "ref_id": None,
    }
    assert items(auth_client, room_id)[1]["reply_to"] == preview
    again = send(other_client, room_id, "국수", "r-2", reply_to_id=original["id"])
    assert again.status_code == 200 and again.json() == reply.json()

    auth_client.patch(f"/api/rooms/{room_id}/messages/{original['id']}", json={"body": "고친 말"})
    assert items(other_client, room_id)[1]["reply_to"]["body"] == "고친 말"


def test_websocket_can_reply(auth_client, other_client, room_id):
    original = send(auth_client, room_id, "원본", "r-1").json()
    with other_client.websocket_connect(f"/api/ws/rooms/{room_id}") as socket:
        assert socket.receive_json()["type"] == "ready"
        frame = {"type": "send", "client_request_id": "ws-1", "body": "답"}
        socket.send_json(frame | {"reply_to_id": original["id"]})
        assert socket.receive_json()["reply_to"]["id"] == original["id"]
        socket.send_json(frame | {"client_request_id": "ws-2", "reply_to_id": 999})
        error = socket.receive_json()
        assert error["type"] == "error" and error["code"] == "NOT_FOUND"


def test_deleted_original_leaves_no_content(auth_client, other_client, room_id):
    original = send(auth_client, room_id, "지울 비밀", "r-1").json()
    reply = send(other_client, room_id, "답장", "r-2", reply_to_id=original["id"]).json()
    auth_client.delete(f"/api/rooms/{room_id}/messages/{original['id']}")

    history = other_client.get(f"/api/rooms/{room_id}/messages")
    assert "지울 비밀" not in history.text
    preview = history.json()["items"][1]["reply_to"]
    assert (preview["message_type"], preview["body"], preview["ref_id"]) == ("deleted", "", None)
    late = send(other_client, room_id, "늦은 답장", "r-3", reply_to_id=original["id"])
    assert (late.status_code, late.json()["code"]) == (409, "INVALID_STATE")

    removed = other_client.delete(f"/api/rooms/{room_id}/messages/{reply['id']}").json()
    assert removed["reply_to"] is None


def test_reply_must_stay_in_same_room(auth_client, other_client, new_client, room_id):
    signed_up(new_client(), "tester3")
    elsewhere = direct(auth_client, "tester3")["id"]
    foreign = send(auth_client, elsewhere, "다른 방의 말", "r-1").json()
    for target in (foreign["id"], 999):
        refused = send(auth_client, room_id, "답장", "r-2", reply_to_id=target)
        assert refused.status_code == 404 and "다른 방의 말" not in refused.text
    assert send(auth_client, room_id, "답장", "r-2", reply_to_id=0).status_code == 422
    assert items(auth_client, room_id) == []


def test_reply_with_and_to_attachment(auth_client, other_client, room_id, monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "chat_media_root", str(tmp_path))
    path = f"/api/rooms/{room_id}/messages/attachment"
    photo = auth_client.post(
        path, data={"client_request_id": "p-1", "body": "사진"}, files={"file": ("a.png", png())}
    ).json()
    form = {"client_request_id": "p-2", "reply_to_id": str(photo["id"])}
    answer = other_client.post(path, data=form, files={"file": ("b.png", png())})
    assert answer.status_code == 201, answer.text
    assert answer.json()["reply_to"]["message_type"] == "image"
    assert answer.json()["reply_to"]["ref_id"] == photo["ref_id"]

    wrong = form | {"client_request_id": "p-3", "reply_to_id": "999"}
    before = len(list((tmp_path / "chat").iterdir()))
    refused = other_client.post(path, data=wrong, files={"file": ("c.png", png())})
    assert refused.status_code == 404
    # 거절한 요청의 파일은 저장소에 남지 않는다.
    assert len(list((tmp_path / "chat").iterdir())) == before


def test_blocked_or_withdrawn_sender_in_reply(auth_client, other_client, new_client, engine):
    third = signed_up(new_client(), "tester3")
    body = {"kind": "group", "title": "셋", "handles": ["tester2", "tester3"]}
    room = auth_client.post("/api/rooms", json=body).json()["id"]
    for api in (other_client, third):
        api.post(f"/api/rooms/{room}/accept")
    original = send(third, room, "셋째의 말", "r-1").json()
    send(other_client, room, "답장", "r-2", reply_to_id=original["id"])

    auth_client.put("/api/users/tester3/block")
    seen = auth_client.get(f"/api/rooms/{room}/messages")
    assert "셋째의 말" not in seen.text and "tester3" not in seen.text
    [reply] = [item for item in seen.json()["items"] if item["message_type"] == "text"]
    assert reply["reply_to"]["message_type"] == "hidden" and reply["reply_to"]["sender"] is None
    assert send(auth_client, room, "답", "r-3", reply_to_id=original["id"]).status_code == 404

    set_user(engine, "tester3", status="withdrawn")
    [_, reply] = [item for item in items(other_client, room) if item["message_type"] == "text"]
    assert reply["reply_to"]["sender"] is None


def test_reading_replies_does_not_query_per_message(auth_client, other_client, room_id, engine):
    originals = [send(auth_client, room_id, f"원본 {n}", f"o-{n}").json() for n in range(8)]
    counted: list[str] = []
    event.listen(engine, "before_cursor_execute", lambda *args: counted.append(args[2]))
    send(other_client, room_id, "답", "a-0", reply_to_id=originals[0]["id"])
    counted.clear()
    items(auth_client, room_id)
    one = len(counted)
    for n in range(1, 8):
        send(other_client, room_id, "답", f"a-{n}", reply_to_id=originals[n]["id"])
    counted.clear()
    items(auth_client, room_id)
    assert len(counted) == one


def test_angry_reaction_can_be_set_and_cleared(auth_client, other_client, room_id):
    message = send(auth_client, room_id, "늦어", "r-1").json()
    path = f"/api/rooms/{room_id}/messages/{message['id']}/reaction"
    result = other_client.put(path, json={"reaction": "angry"})
    assert result.json() == {
        "my_reaction": "angry",
        "reactions": [{"reaction": "angry", "count": 1}],
    }
    assert items(auth_client, room_id)[0]["reactions"] == [{"reaction": "angry", "count": 1}]
    assert other_client.delete(path).json()["reactions"] == []


def test_question_reaction_replace_and_clear(auth_client, other_client, room_id):
    message = send(auth_client, room_id, "몇 시에 만날까?", "question-1").json()
    path = f"/api/rooms/{room_id}/messages/{message['id']}/reaction"
    assert other_client.put(path, json={"reaction": "like"}).status_code == 200
    expected = [{"reaction": "question", "count": 1}]
    result = other_client.put(path, json={"reaction": "question"})
    assert result.json() == {"my_reaction": "question", "reactions": expected}
    assert items(auth_client, room_id)[0]["reactions"] == expected
    assert items(other_client, room_id)[0]["my_reaction"] == "question"
    assert other_client.delete(path).json()["reactions"] == []
    assert items(auth_client, room_id)[0]["reactions"] == []
