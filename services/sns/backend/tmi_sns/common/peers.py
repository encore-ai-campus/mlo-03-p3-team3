"""한 서버에서 함께 도는 SNS 프로세스끼리 채팅 알림과 빈도 제한 횟수를 나눈다.

채팅 연결과 횟수는 프로세스 메모리에 있다. CPU 코어를 모두 쓰려고 WEB_CONCURRENCY로 프로세스를
늘리면 서로 모르게 되므로, 같은 uvicorn이 띄운 프로세스에 유닉스 소켓으로 알린다.
프로세스가 하나이거나 유닉스 소켓이 없는 컴퓨터에서는 아무것도 하지 않는다.
"""

import asyncio
import json
import logging
import os
import socket
import tempfile
from collections.abc import Callable
from pathlib import Path

logger = logging.getLogger("app.errors")


class Peers:
    def __init__(self) -> None:
        self._handlers: dict[str, Callable[..., None]] = {}
        self._socket: socket.socket | None = None

    def on(self, kind: str, handler: Callable[..., None]) -> None:
        self._handlers[kind] = handler

    def open(self, folder: Path | None = None, name: str | None = None) -> None:
        """이벤트 루프 안에서 부른다. folder와 name은 시험에서만 정한다."""
        if folder is None:
            if int(os.getenv("WEB_CONCURRENCY") or 1) < 2 or not hasattr(socket, "AF_UNIX"):
                return
            folder = Path(tempfile.gettempdir()) / f"tmi-sns-{os.getuid()}-{os.getppid()}"
        folder.mkdir(mode=0o700, exist_ok=True)
        if folder.is_symlink() or folder.stat().st_uid != os.getuid():
            raise RuntimeError(f"다른 계정이 만든 폴더입니다: {folder}")
        self._folder, self._path = folder, folder / (name or str(os.getpid()))
        self._path.unlink(missing_ok=True)
        self._socket = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
        self._socket.setblocking(False)
        self._socket.bind(str(self._path))
        asyncio.get_running_loop().add_reader(self._socket.fileno(), self._read)

    def close(self) -> None:
        if self._socket is None:
            return
        asyncio.get_running_loop().remove_reader(self._socket.fileno())
        self._socket.close()
        self._socket = None
        self._path.unlink(missing_ok=True)

    def send(self, kind: str, *args) -> None:
        """다른 프로세스에 알린다. 스레드에서 불러도 된다. 받는 쪽이 바빠도 기다리지 않는다."""
        sender = self._socket
        if sender is None:
            return
        data = json.dumps([kind, *args], ensure_ascii=False).encode()
        for path in self._folder.iterdir():
            if path == self._path:
                continue
            try:
                sender.sendto(data, str(path))
            except (ConnectionRefusedError, FileNotFoundError):
                path.unlink(missing_ok=True)  # 갑자기 죽은 프로세스가 남긴 것
            except OSError as error:
                # 채팅은 다시 연결할 때 after_seq로 이어 받는다.
                logger.error("프로세스 사이 알림 실패 %s: %s", kind, type(error).__name__)

    def _read(self) -> None:
        while self._socket is not None:
            try:
                kind, *args = json.loads(self._socket.recv(1 << 20))
            except BlockingIOError:
                return
            self._handlers[kind](*args)


peers = Peers()
