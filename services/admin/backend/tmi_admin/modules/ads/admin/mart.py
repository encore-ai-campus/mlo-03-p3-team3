"""요청서 4의 광고 성과. Spark(ad_mart)가 매일 activity_hourly에 넣은 숫자를 더하기만 한다.

광고주 화면(tmi_advertiser/modules/ads/insights.py)도 같은 행을 읽는다. 계산을 바꾸면 둘을 함께
고친다. 두 값이 같은지는 tests/ads/test_ad_insights.py가 확인한다.
"""

from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from typing import Literal

from sqlalchemy import bindparam, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from tmi_admin.core.errors import AppError
from tmi_admin.db.base import utcnow
from tmi_admin.modules.ads.admin.report import JOIN, KEYS, KST, Level
from tmi_admin.modules.ads.models import AdCampaign, AdGroup, Advertiser

Audience = Literal["real", "virtual", "unknown"]

COUNTS = (
    *("served", "exposed", "viewable", "clicks", "conversions", "hides", "spend"),
    *("follow_conversions", "like_conversions", "net_charges", "recovered"),
    *("repeat_clicks", "duplicate_clicks", "reversed_clicks", "interest_matches", "known_matches"),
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
NUMBERS = (
    "SELECT {key} AS k, metric, SUM(value) AS n, COUNT(*) AS parts, "
    "MAX(is_provisional) AS pending FROM tmi_admin.activity_hourly "
    f"WHERE {PERIOD} AND metric IN :metrics AND {{scope}} GROUP BY k, metric"
)
TREND = ("served", "clicks", "conversions", "follow_conversions", "like_conversions", "spend")
# 소재가 속한 곳. 이름은 같은 줄에서 가져온다.
OWNERS = text(
    "SELECT c.id AS creative, g.id AS grp, p.id AS campaign, a.id AS advertiser, "
    "COALESCE(c.name, c.headline) AS creative_name, g.name AS group_name, "
    "p.name AS campaign_name, a.name AS advertiser_name FROM tmi_ads.ad_creatives c "
    "JOIN tmi_ads.ad_groups g ON g.id = c.ad_group_id "
    "JOIN tmi_ads.ad_campaigns p ON p.id = g.campaign_id "
    "JOIN tmi_ads.advertisers a ON a.id = p.advertiser_id"
)
COLUMNS = {
    "advertiser": ("advertiser", "advertiser_name"),
    "campaign": ("campaign", "campaign_name"),
    "group": ("grp", "group_name"),
    "creative": ("creative", "creative_name"),
}
# 거를 때 쓰는 바로 위 대상
PARENTS: dict[Level, tuple[Level, type]] = {
    "campaign": ("advertiser", Advertiser),
    "group": ("campaign", AdCampaign),
    "creative": ("group", AdGroup),
}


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


def _ratio(top: int | None, bottom: int | None, scale: int = 100) -> float | None:
    return round(top * scale / bottom, 2) if top is not None and bottom else None


def _fatigue(n: Counter, days: int) -> dict | None:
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


def _measure(
    row_id: int | None,
    name: str | None,
    row: Numbers,
    people: tuple[int, int] | None,
    days: int,
    complete: bool,
) -> dict:
    n = row.n
    # 금액을 모르는 광고(CPM)가 하나라도 섞이면 합계도 모른다.
    known = row.parts["spend"] == row.parts["served"]
    spend = n["spend"] if known else None
    invalid = n["repeat_clicks"] + n["duplicate_clicks"] + n["reversed_clicks"]
    reach, views = people or (None, None)
    tired = _fatigue(n, days)
    return {
        "id": row_id,
        "name": name,
        **{key: n[key] for key in ("served", "exposed", "viewable", "clicks", "conversions")},
        "reach": reach,
        "frequency": _ratio(views, reach, 1),
        "recorded_clicks": n["clicks"] + invalid,
        "invalid": invalid,
        "repeated": n["repeat_clicks"],
        "duplicated": n["duplicate_clicks"],
        "reversed": n["reversed_clicks"],
        "ctr": _ratio(n["clicks"], n["viewable"]),
        "net_charges": n["net_charges"] if known else None,
        "spend": spend,
        "cpc": _ratio(spend, n["clicks"], 1),
        "follows": n["follow_conversions"],
        "likes": n["like_conversions"],
        "cvr": _ratio(n["conversions"], n["clicks"]),
        "cpa": _ratio(spend, n["conversions"], 1),
        "hides": n["hides"],
        "hide_rate": _ratio(n["hides"], n["exposed"]),
        "matched": n["interest_matches"],
        "known": n["known_matches"],
        "match_rate": _ratio(n["interest_matches"], n["known_matches"]),
        "recovered": n["recovered"],
        "fatigue_drop": tired and tired["drop_pct"],
        "fatigue": tired,
        # 회원별 기록이 있어야 셀 수 있다. 이상 클릭 거르기(ADS-F4)는 다음 단계다.
        "review_count": None,
        "final": complete and not row.pending,
    }


def _kst_day(value: datetime | str) -> date:
    value = datetime.fromisoformat(value) if isinstance(value, str) else value  # SQLite
    return (value + KST).date()


def today() -> date:
    return _kst_day(utcnow())


def _sums(db: Session, key: str, metrics: tuple[str, ...], scope: dict) -> dict:
    """key(소재나 날짜)별 숫자. scope는 기간과, 회원 구분 전체나 고른 소재들이다."""
    lists = ["days", "metrics", *(["owners"] if "owners" in scope else [])]
    where = "dimension IN :owners" if "owners" in scope else "dimension LIKE :audience"
    query = text(NUMBERS.format(key=key, scope=where)).bindparams(
        *(bindparam(name, expanding=True) for name in lists)
    )
    found: dict = {}
    names = [f"ad_mart_{name}" for name in metrics]
    for k, metric, n, parts, pending in db.execute(query, scope | {"metrics": names}):
        name = metric.removeprefix("ad_mart_")
        one = Numbers(Counter({name: int(n)}), Counter({name: parts}), bool(pending))
        found.setdefault(k, Numbers()).add(one)
    return found


def _people(db: Session, level: Level, first: date, last: date, parent: int | None) -> dict:
    """번호별 (본 회원 수, 그 회원들의 유효 노출). None은 전체다. 실제 회원만 저장돼 있다."""
    params = {"first": first, "last": last}
    only = ""
    if parent is not None:
        only, params["parent"] = f"AND {KEYS[PARENTS[level][0]]} = :parent ", parent
    query = (
        "SELECT {key} AS id, COUNT(DISTINCT t.user_id) AS reach, SUM(t.viewable) AS views "
        f"FROM tmi_admin.ad_reach_daily t {JOIN}"
        f"WHERE t.stat_date BETWEEN :first AND :last {only}{{group}}"
    )
    found = {}
    for key, group in ((KEYS[level], f"GROUP BY {KEYS[level]}"), ("NULL", "")):
        for row_id, reach, views in db.execute(text(query.format(key=key, group=group)), params):
            found[row_id] = (reach, int(views or 0))
    return found


def _parent(db: Session, level: Level, parent_id: int | None) -> dict | None:
    if parent_id is None:
        return None
    if level not in PARENTS:
        raise AppError(422, "INVALID_PARENT", "광고주는 상위 대상으로 거를 수 없습니다.")
    found = db.get(PARENTS[level][1], parent_id)
    if not found:
        raise AppError(404, "NOT_FOUND", "상위 대상을 찾을 수 없습니다.")
    return {"id": found.id, "name": found.name}


def _daily(days: list[date], found: dict[date, Numbers], pending: set[date]) -> list[dict]:
    """집계한 날의 합. 광고가 없던 날은 0이다."""
    rows = []
    for day in days:
        row = found.get(day, Numbers())
        known = row.parts["spend"] == row.parts["served"]
        rows.append(
            {
                "date": day,
                "clicks": row.n["clicks"],
                "conversions": row.n["conversions"],
                "follows": row.n["follow_conversions"],
                "likes": row.n["like_conversions"],
                "spend": row.n["spend"] if known else None,
                "final": not row.pending and day not in pending,
            }
        )
    return rows


def read(
    db: Session,
    first: date,
    last: date,
    level: Level,
    audience: Audience,
    parent_id: int | None = None,
) -> dict:
    parent = _parent(db, level, parent_id)
    empty = {
        "audience": audience,
        "parent": parent,
        "since": None,
        "final_until": None,
        "through": None,
        "missing_days": [],
        "total": None,
        "rows": [],
        "daily": [],
    }
    every = [first + timedelta(days=n) for n in range((last - first).days + 1)]
    span = {"days": [datetime.combine(day, time.min) - KST for day in every]}
    try:
        since = db.scalar(SINCE)
        done = {_kst_day(value) for value in db.scalars(DAYS, span)}
        owners = {row.creative: row for row in db.execute(OWNERS)} if done else {}
        scope = span | {"audience": f"{audience}:%"}
        if parent:
            key = COLUMNS[PARENTS[level][0]][0]
            mine = [row.creative for row in owners.values() if getattr(row, key) == parent_id]
            scope = span | {"owners": [f"{audience}:{creative}" for creative in mine]}
        numbers = _sums(db, "dimension", COUNTS, scope) if done else {}
        trend = _sums(db, "bucket_start", TREND, scope) if numbers else {}
        people = (
            _people(db, level, first, last, parent_id) if numbers and audience == "real" else {}
        )
    except SQLAlchemyError:
        db.rollback()
        return empty | {"state": "unavailable"}
    since = since and _kst_day(since)
    # 자료가 시작되기 전의 날은 빠진 날이 아니다.
    # 오늘은 낮에 3시간마다 넣은 잠정값(today_ads)이 있을 때만 센다.
    every = [day for day in every if since and day >= since and (day < today() or day in done)]
    open_day = {today()} & done
    missing = [day for day in every if day not in done]
    head = empty | {
        "through": every[-1] if every else None,
        "since": since,
        "missing_days": missing,
    }
    if not done:
        return head | {"state": "missing"}

    key, label = COLUMNS[level]
    groups: dict[int | None, Numbers] = {}
    titles: dict[int | None, str | None] = {}
    total = Numbers()
    for dimension, one in numbers.items():
        owner = owners.get(int(dimension.partition(":")[2]))
        row_id = getattr(owner, key) if owner else None
        titles[row_id] = getattr(owner, label) if owner else None
        groups.setdefault(row_id, Numbers()).add(one)
        total.add(one)
    by_day = {_kst_day(k): row for k, row in trend.items()}
    final_until = None
    for day in every:  # 앞에서부터 빠지거나 집계 중인 날을 만나기 전까지
        if day not in done or day in open_day or (day in by_day and by_day[day].pending):
            break
        final_until = day

    def measured(row_id: int | None, row: Numbers, seen: tuple[int, int] | None) -> dict:
        if audience == "real":
            seen = seen or (0, 0)
        return _measure(
            row_id, titles.get(row_id), row, seen, len(done), not missing and not open_day
        )

    rows = [
        measured(row_id, row, people.get(row_id) if row_id is not None else None)
        for row_id, row in groups.items()
    ]
    rows.sort(key=lambda row: (-row["served"], row["id"] or 0))
    whole = measured(None, total, people.get(None)) if rows else None
    return head | {
        "state": "partial" if missing else "ready",
        "final_until": final_until,
        "total": whole and whole | {"name": None},
        "rows": rows,
        "daily": _daily([day for day in every if day in done], by_day, open_day),
    }
