from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal

from fastapi import Depends, Query
from pydantic import AwareDatetime

from tmi_admin.core.errors import AppError


@dataclass(frozen=True)
class Interval:
    start: datetime
    end: datetime
    previous_start: datetime
    previous_end: datetime
    unit: str


def period(
    start: Annotated[AwareDatetime, Query(alias="from")],
    to: AwareDatetime,
    compare: Literal["previous", "day_ago", "week_ago"] = "previous",
    granularity: Literal["minute", "hour", "day"] = "hour",
) -> Interval:
    start = start.astimezone(UTC).replace(tzinfo=None)
    end = to.astimezone(UTC).replace(tzinfo=None)
    span = end - start
    if not timedelta(0) < span <= timedelta(days=31) or start.year < 2000 or end.year > 2100:
        raise AppError(422, "INVALID_PERIOD", "조회 기간을 31일 이내로 설정하세요.")
    if granularity == "minute" and span > timedelta(days=1):
        raise AppError(422, "INVALID_PERIOD", "분 단위는 24시간 이내에서만 볼 수 있습니다.")
    shift = {"previous": span, "day_ago": timedelta(days=1), "week_ago": timedelta(days=7)}[compare]
    return Interval(start, end, start - shift, end - shift, granularity)


Window = Annotated[Interval, Depends(period)]
