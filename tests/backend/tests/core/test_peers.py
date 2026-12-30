"""한 서버의 SNS 프로세스 둘이 채팅과 빈도 제한을 나누는지 본다. 실제 유닉스 소켓을 쓴다."""

import asyncio
import socket
from types import SimpleNamespace

import pytest

from tmi_sns.common import peers as module
from tmi_sns.common.peers import Peers
from tmi_sns.common.ratelimit import RateLimiter
from tmi_sns.core.errors import AppError
from tmi_sns.modules.chat import hub as chat

needs_unix = pytest.mark.skipif(not hasattr(socket, "AF_UNIX"), reason="유닉스 소켓 없음")


class Screen:
    def __init__(self):
        self.got, self.code = [], None

    async def send_json(self, data):
        self.got.append(data)

    async def close(self, code):
        self.code = code


async def settle():
    for _ in range(20):
        await asyncio.sleep(0.005)


@needs_unix
def test_room_message_reaches_the_other_process(tmp_path, monkeypatch):
    async def run():
        ends = [Peers(), Peers()]
        hubs = []
        for number, end in enumerate(ends):
            monkeypatch.setattr(chat, "peers", end)
            hubs.append(chat.RoomHub())
            end.open(tmp_path, str(number))
        here, there, other_room = Screen(), Screen(), Screen()
        hubs[0].add(7, here)
        hubs[1].add(7, there)
        hubs[1].add(8, other_room)
        monkeypatch.setattr(chat, "peers", ends[0])
        for seq in range(50):
            await hubs[0].broadcast(7, {"type": "message", "seq": seq, "content": "안녕" * 500})
            await asyncio.sleep(0.001)  # 받는 쪽은 다른 프로세스라 그 사이에 읽는다.
        await settle()
        assert [m["seq"] for m in there.got] == [m["seq"] for m in here.got] == list(range(50))
        assert other_room.got == []
        await hubs[0].close_room(7)
        await settle()
        assert here.code == there.code == 4403
        for end in ends:
            end.close()
        assert list(tmp_path.iterdir()) == []

    asyncio.run(run())


@needs_unix
def test_rate_limit_counts_both_processes(tmp_path, monkeypatch):
    async def run():
        ends, limiters = [Peers(), Peers()], [RateLimiter(), RateLimiter()]
        for number, (end, limiter) in enumerate(zip(ends, limiters, strict=True)):
            end.on("hit", limiter.record)
            end.open(tmp_path, str(number))
        for turn in range(4):
            monkeypatch.setattr("tmi_sns.common.ratelimit.peers", ends[turn % 2])
            # 요청은 스레드에서 처리한다.
            await asyncio.to_thread(limiters[turn % 2].consume, "login:a", 4, 60)
            await settle()
        for limiter in limiters:
            with pytest.raises(AppError):
                limiter.check("login:a", 4, 60)
            limiter.check("login:b", 4, 60)
        for end in ends:
            end.close()

    asyncio.run(run())


@needs_unix
def test_dead_process_is_skipped(tmp_path):
    async def run():
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as dead:
            dead.bind(str(tmp_path / "dead"))
        end = Peers()
        end.open(tmp_path, "0")
        end.send("hit", "a", 1)
        assert [path.name for path in tmp_path.iterdir()] == ["0"]
        end.close()

    asyncio.run(run())


def test_single_process_opens_nothing(monkeypatch):
    monkeypatch.delenv("WEB_CONCURRENCY", raising=False)
    monkeypatch.setattr(module, "tempfile", SimpleNamespace(gettempdir=lambda: 1 / 0))
    end = Peers()
    end.open()
    end.send("hit", "a", 1)
    end.close()
