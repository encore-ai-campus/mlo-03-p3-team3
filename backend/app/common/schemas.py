"""여러 모듈이 같이 쓰는 응답 조각 (API 명세 §2)."""

from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, PlainSerializer


def _iso_utc(value: datetime) -> str:
    return value.replace(tzinfo=None).isoformat(timespec="milliseconds") + "Z"


# DB의 UTC naive 시각을 "2026-12-18T05:00:00.000Z" 형식으로 내보낸다.
UtcTimestamp = Annotated[datetime, PlainSerializer(_iso_utc, return_type=str)]


class UserSummary(BaseModel):
    handle: str
    nickname: str
    avatar_url: str | None = None
