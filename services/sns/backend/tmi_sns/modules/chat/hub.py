"""WebSocket 연결 모음 (BE-CHAT-03).

프로세스 메모리라서 FastAPI가 2대면 같은 서버에 붙은 연결끼리만 바로 받는다.
다른 서버 연결은 재접속·after_seq 복구로 받는다.
서버 간 전달은 API 명세 Q-3 결정 후 이 모듈에서만 바꾼다.
"""

from collections import defaultdict

from fastapi import WebSocket
from starlette.websockets import WebSocketDisconnect


class RoomHub:
    def __init__(self) -> None:
        self._rooms: dict[int, set[WebSocket]] = defaultdict(set)

    def add(self, room_id: int, socket: WebSocket) -> None:
        self._rooms[room_id].add(socket)

    def remove(self, room_id: int, socket: WebSocket) -> None:
        sockets = self._rooms.get(room_id)
        if sockets is None:
            return
        sockets.discard(socket)
        if not sockets:
            del self._rooms[room_id]

    async def broadcast(self, room_id: int, data: dict) -> None:
        for socket in list(self._rooms.get(room_id, ())):
            try:
                await socket.send_json(data)
            except Exception:  # noqa: BLE001 - 끊긴 연결 하나 때문에 나머지 전송을 멈추지 않는다.
                self.remove(room_id, socket)

    async def close_room(self, room_id: int) -> None:
        for socket in self._rooms.pop(room_id, ()):
            try:
                await socket.send_json({"type": "room_deleted", "room_id": room_id})
                await socket.close(code=4403)
            except (RuntimeError, WebSocketDisconnect):
                continue


hub = RoomHub()
