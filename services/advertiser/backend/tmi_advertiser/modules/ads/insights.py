"""요청서 4의 소재별 성과. Spark(ad_mart)가 매일 activity_hourly에 넣은 숫자를 더하기만 한다.

오늘은 낮에 3시간마다 넣은 잠정값(today_ads)이 있을 때만 넣고, 없으면 빠진 날로 세지 않는다.
숫자의 뜻은 docs/design/api-spec-admin.md 3.7절에 있다. 관리자 화면(ads/admin/mart.py)도 같은
행을 읽으므로 같은 소재와 기간이면 값이 같다.
"""

import logging
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Literal

from sqlalchemy import bindparam, select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from tmi_advertiser.db.base import utcnow
from tmi_advertiser.modules.ads.billing import kst_start
from tmi_advertiser.modules.ads.models import AdCampaign, AdCreative, AdGroup
from tmi_advertiser.modules.ads.states import KST, image_url
from tmi_advertiser.modules.posts.models import MediaAsset

logger = logging.getLogger("app.ads")
Group = Literal["creative", "campaign", "day"]
# 실제 회원과 시뮬레이션 회원. 섞은 값은 만들지 않는다.
Audience = Literal["real", "virtual"]
# 광고주 화면이 처음 보여 줄 쪽. 실제 회원이 늘면 여기만 "real"로 바꾼다.
DEFAULT_AUDIENCE: Audience = "virtual"
OTHER: dict[Audience, Audience] = {"real": "virtual", "virtual": "real"}

COUNTS = (
    *("served", "exposed", "viewable", "clicks", "conversions", "hides", "spend"),
    *("follow_conversions", "like_conversions"),
    *("repeat_clicks", "duplicate_clicks", "reversed_clicks"),
    *("first_exposed", "first_viewable", "later_exposed", "later_viewable"),
)
MIN_EXPOSED = 50  # 이보다 적게 보인 구간의 비율은 믿기 어렵다.
DONE = "metric = 'ad_mart_days' AND dimension = 'done'"
PERIOD = "bucket_start IN :days"  # 하루의 숫자는 한국 시간 0시 자리에만 있다.
SINCE = text(
    f"SELECT bucket_start FROM tmi_admin.activity_hourly WHERE {DONE} ORDER BY bucket_start LIMIT 1"
)
DAYS = text(
    f"SELECT bucket_start FROM tmi_admin.activity_hourly WHERE {DONE} AND {PERIOD}"
).bindparams(bindparam("days", expanding=True))
HAS_DATA = text(
    f"SELECT 1 FROM tmi_admin.activity_hourly WHERE {PERIOD} AND metric = 'ad_mart_served' "
    "AND dimension IN :owners LIMIT 1"
).bindparams(bindparam("days", expanding=True), bindparam("owners", expanding=True))
NUMBERS = """
SELECT {key} AS k, metric, SUM(value) AS n, COUNT(*) AS parts, MAX(is_provisional) AS pending
FROM tmi_admin.activity_hourly
WHERE {period} AND metric IN :metrics AND dimension IN :owners GROUP BY k, metric
"""


@dataclass
class Numbers:
    """더할 수 있는 숫자. parts는 그 숫자가 있는 (날짜, 소재)의 수다."""

    n: Counter = field(default_factory=Counter)
    parts: Counter = field(default_factory=Counter)
    pending: bool = False

    def add(self, other: "Numbers") -> None:
        self.n.update(other.n)
        self.parts.update(other.parts)
        self.pending = self.pending or other.pending


def ratio(top: int | None, bottom: int, scale: int = 100) -> float | None:
    return round(top * scale / bottom, 2) if top is not None and bottom else None


def fatigue(n: Counter, days: int) -> dict | None:
    """첫 노출보다 4번째부터의 유효 노출률이 30% 넘게 낮으면 소재를 바꿀 때다(ADS-F3)."""
    first, later = n["first_exposed"], n["later_exposed"]
    early, late = n["first_viewable"], n["later_viewable"]
    if min(first, later) < MIN_EXPOSED or not early:
        return None
    return {
        "drop_pct": round(100 * (1 - late * first / (early * later)), 1),
        "review": late * first * 10 < early * later * 7,
        "days": days,
    }


def measure(row: Numbers, days: int, complete: bool) -> dict:
    n = row.n
    # 금액을 모르는 광고(CPM)가 하나라도 섞이면 합계도 모른다.
    spend = n["spend"] if row.parts["spend"] == row.parts["served"] else None
    why = {name: n[name] for name in ("repeat_clicks", "duplicate_clicks", "reversed_clicks")}
    return {
        **{name: n[name] for name in ("served", "exposed", "viewable", "clicks", "hides")},
        "ctr": ratio(n["clicks"], n["viewable"]),
        "invalid_clicks": sum(why.values()),
        **why,
        "conversions": n["conversions"],
        "follows": n["follow_conversions"],
        "likes": n["like_conversions"],
        "spend": spend,
        "cvr": ratio(n["conversions"], n["clicks"]),
        "cpa": ratio(spend, n["conversions"], 1),
        "final": complete and not row.pending,
        "fatigue": fatigue(n, days),
    }


def kst_day(value: datetime | str) -> date:
    value = datetime.fromisoformat(value) if isinstance(value, str) else value  # SQLite
    return (value + KST).date()


def today() -> date:
    return kst_day(utcnow())


def _numbers(db: Session, key: str, metrics: Iterable[str], owners: list[str], span: dict) -> dict:
    query = text(NUMBERS.format(key=key, period=PERIOD)).bindparams(
        *(bindparam(name, expanding=True) for name in ("days", "metrics", "owners"))
    )
    found: dict = {}
    names = [f"ad_mart_{name}" for name in metrics]
    for k, metric, n, parts, pending in db.execute(
        query, span | {"metrics": names, "owners": owners}
    ):
        row = found.setdefault(k, Numbers())
        name = metric.removeprefix("ad_mart_")
        row.n[name], row.parts[name] = int(n), parts
        row.pending = row.pending or bool(pending)
    return found


def _final_until(days: list[date], done: set[date], pending: set[date]) -> date | None:
    """앞에서부터 빠지거나 집계 중인 날을 만나기 전까지의 마지막 날."""
    last = None
    for day in days:
        if day not in done or day in pending:
            break
        last = day
    return last


def read(
    db: Session, advertiser_id: int, first: date, last: date, group_by: Group, audience: Audience
) -> dict:
    """광고주 본인의 소재만 읽는다. 소재 번호는 로그인한 광고주의 것에서만 고른다."""
    empty = {
        "group_by": group_by,
        "audience": audience,
        "other_has_data": False,
        "since": None,
        "final_until": None,
        "through": None,
        "missing_days": [],
        "total": None,
        "items": [],
    }
    own = {
        row.id: row
        for row in db.execute(
            select(
                AdCreative.id,
                AdCreative.name,
                AdCreative.headline,
                AdCreative.ad_group_id,
                AdCampaign.id.label("campaign_id"),
                AdCampaign.name.label("campaign_name"),
                MediaAsset.storage_key,
            )
            .join(AdGroup, AdGroup.id == AdCreative.ad_group_id)
            .join(AdCampaign, AdCampaign.id == AdGroup.campaign_id)
            .outerjoin(
                MediaAsset,
                (MediaAsset.id == AdCreative.media_id) & (MediaAsset.status != "deleted"),
            )
            .where(AdCampaign.advertiser_id == advertiser_id)
            .order_by(AdCreative.id)
        )
    }
    owners = [f"{audience}:{creative}" for creative in own]
    every = [first + timedelta(days=n) for n in range((last - first).days + 1)]
    span = {"days": [kst_start(day) for day in every]}
    key = "bucket_start" if group_by == "day" else "dimension"
    try:
        since = db.scalar(SINCE)
        done = {kst_day(value) for value in db.scalars(DAYS, span)}
        found = _numbers(db, key, COUNTS, owners, span) if owners else {}
        others = [f"{OTHER[audience]}:{creative}" for creative in own]
        other = bool(others and db.scalar(HAS_DATA, span | {"owners": others}))
        by_day = (
            _numbers(db, "bucket_start", ("served",), owners, span)
            if owners and group_by != "day"
            else found
        )
    except SQLAlchemyError:
        db.rollback()
        logger.warning("광고 전환 집계를 읽지 못했습니다.", exc_info=True)
        return {"state": "unavailable"} | empty
    since = since and kst_day(since)
    # 자료가 시작되기 전의 날은 빠진 날이 아니다.
    every = [day for day in every if since and day >= since and (day < today() or day in done)]
    open_day = {today()} & done
    missing = [day for day in every if day not in done]
    head = {
        "through": every[-1] if every else None,
        "since": since,
        "missing_days": missing,
        "other_has_data": other,
    }
    if not done:
        return empty | head | {"state": "missing"}

    groups: dict[int | date, Numbers] = {}
    total = Numbers()
    for k, row in found.items():
        if group_by == "day":
            k = kst_day(k)
        else:
            k = int(k.partition(":")[2])
            k = own[k].campaign_id if group_by == "campaign" else k
        groups.setdefault(k, Numbers()).add(row)
        total.add(row)
    pictures = {row.campaign_id: row for row in reversed(own.values())}
    items = []
    for k, row in groups.items():
        name = image = None
        if group_by != "day":
            ad = own[k] if group_by == "creative" else pictures[k]
            name = (ad.name or ad.headline) if group_by == "creative" else ad.campaign_name
            image = image_url(ad.storage_key)
        items.append(
            {
                "id": None if group_by == "day" else k,
                "date": k if group_by == "day" else None,
                **(
                    {
                        "creative_id": k,
                        "ad_group_id": own[k].ad_group_id,
                        "campaign_id": own[k].campaign_id,
                    }
                    if group_by == "creative"
                    else {}
                ),
                "name": name,
                "image_url": image,
                **measure(
                    row,
                    1 if group_by == "day" else len(done),
                    not missing and not (open_day if group_by != "day" else {k} & open_day),
                ),
            }
        )
    if group_by == "day":
        items.sort(key=lambda item: item["date"], reverse=True)
    else:
        items.sort(key=lambda item: (-item["served"], item["id"]))
    pending = {kst_day(k) for k, row in by_day.items() if row.pending} | open_day
    return (
        empty
        | head
        | {
            "state": "partial" if missing else "ready",
            "final_until": _final_until(every, done, pending),
            "total": measure(total, len(done), not missing and not open_day) if items else None,
            "items": items,
        }
    )
