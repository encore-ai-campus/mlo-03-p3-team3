import asyncio
import json
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from functools import partial
from typing import Annotated

from fastapi import Depends
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from tmi_sns.core.config import settings
from tmi_sns.core.errors import service_unavailable

# SQLAlchemy 기본값과 같다. 아래 순서표 수와 늘 맞도록 여기서 정한다.
POOL_SIZE, MAX_OVERFLOW = 5, 10
SLOT_WAIT_SECONDS = 10

engine = (
    create_engine(
        settings.database_url,
        pool_pre_ping=True,
        pool_size=POOL_SIZE,
        max_overflow=MAX_OVERFLOW,
        # 한글을 \uXXXX(6바이트)로 바꾸지 않고 그대로(3바이트) 저장한다. 이벤트에 본문이 들어간다.
        json_serializer=partial(json.dumps, ensure_ascii=False, separators=(",", ":")),
    )
    if settings.database_url
    else None
)
slots = asyncio.Semaphore(POOL_SIZE + MAX_OVERFLOW)


async def db_slot() -> AsyncIterator[None]:
    """DB를 쓸 요청을 연결 수만큼만 들여보낸다(#216).

    스레드에서 연결을 기다리면, 기다리는 요청이 스레드를 모두 차지해 연결을 쥔 요청이 끝나지
    못한다. 그래서 스레드를 쓰기 전에 이벤트 루프에서 순서를 기다린다.
    """
    try:
        async with asyncio.timeout(SLOT_WAIT_SECONDS):
            await slots.acquire()
    except TimeoutError:
        raise service_unavailable() from None
    try:
        yield
    finally:
        slots.release()


# Depends를 쓸 수 없는 WebSocket 작업용
hold_db_slot = asynccontextmanager(db_slot)


def get_db(_slot: Annotated[None, Depends(db_slot, scope="function")] = None) -> Iterator[Session]:
    """요청 하나에 세션 하나. 서비스 함수가 commit하고, 커밋하지 않은 변경은 닫을 때 되돌린다."""
    if engine is None:
        raise service_unavailable()

    with Session(engine) as session:
        yield session
