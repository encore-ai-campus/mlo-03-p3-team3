"""광고 성과 리포트 (AD06, #259). data-pipelines/transforms/ad_performance.py가 만든 표를 읽는다.

지표의 뜻은 기획서 §4.15를 따른다. 나눌 값이 없으면 0이 아니라 None이다.
"""

import csv
import json
from collections import Counter
from datetime import date, datetime, time, timedelta
from io import StringIO
from typing import Literal

from fastapi import Response
from sqlalchemy.orm import Session

from tmi_admin.core.errors import AppError
from tmi_admin.modules.analytics.repository import analytics
from tmi_admin.modules.analytics.window import Interval

Level = Literal["advertiser", "campaign", "group", "creative"]
KST = timedelta(hours=9)
JOB = "ad_performance"
# 몇 번만 보인 광고의 중앙값은 믿기 어렵다(체류 시간 집계와 같은 기준).
MIN_SAMPLES = 50
KEYS = {
    "advertiser": "p.advertiser_id",
    "campaign": "g.campaign_id",
    "group": "g.id",
    "creative": "c.id",
}
JOIN = (
    "JOIN tmi_ads.ad_creatives c ON c.id = t.creative_id "
    "JOIN tmi_ads.ad_groups g ON g.id = c.ad_group_id "
    "JOIN tmi_ads.ad_campaigns p ON p.id = g.campaign_id "
)
SUMS = ("served", "viewable", "clicks", "invalid_clicks", "spend")
CSV_COLUMNS = (
    ("id", "번호"),
    ("name", "이름"),
    ("served", "내보냄"),
    ("exposed", "화면에 나타남"),
    ("viewable", "유효 노출"),
    ("viewable_pct", "유효 노출률(%)"),
    ("dwell_p50_ms", "보인 시간 중앙값(ms)"),
    ("clicks", "클릭"),
    ("invalid_clicks", "무효 클릭"),
    ("ctr_pct", "CTR(%)"),
    ("spend", "지출"),
    ("budget_spend", "예산에서 쓴 금액"),
    ("cpm", "CPM"),
    ("cpc", "CPC"),
    ("reach", "도달"),
    ("frequency", "빈도"),
)


def _days(start: datetime, end: datetime) -> tuple[date, date]:
    """한국 시간 첫날과 마지막 날. 도달과 보인 시간은 하루 단위로만 저장돼 있다."""
    first, last = start + KST, end + KST
    if first.time() != time.min or last.time() != time.min:
        raise AppError(
            422, "INVALID_PERIOD", "광고 리포트는 한국 시간 0시부터 하루 단위로 조회하세요."
        )
    return first.date(), last.date() - timedelta(days=1)


def _ratio(top: float, bottom: float, scale: int = 1) -> float | None:
    return round(top / bottom * scale, 2) if bottom else None


def _median(histogram: Counter) -> int | None:
    """분포에서 구한 중앙값. 구간의 가운데 값이라 10초까지는 최대 0.125초 차이가 난다."""
    total = histogram.total()
    if total < MIN_SAMPLES:
        return None
    passed = 0
    for start in sorted(histogram):
        passed += histogram[start]
        if passed * 2 >= total:
            width = 250 if start < 10_000 else 1000
            return start if start >= 60_000 else start + width // 2
    return None


def _measure(
    db: Session, level: Level, row_id: int | None, start: datetime, end: datetime
) -> dict[int, dict]:
    """번호별 지표. 기록이 하나도 없는 광고는 넣지 않는다."""
    key, first_last = KEYS[level], _days(start, end)
    only = f"AND {key} = :id " if row_id is not None else ""
    times = {"start": start, "end": end, "first": first_last[0], "last": first_last[1]}
    if row_id is not None:
        times["id"] = row_id

    def read(columns: str, table: str, when: str, group: str = "") -> list:
        sql = f"SELECT {key} AS id, {columns} FROM {table} t {JOIN}WHERE {when} {only}{group}"
        return analytics(db, sql, **times)

    hourly = "t.bucket_start >= :start AND t.bucket_start < :end"
    daily = "t.stat_date BETWEEN :first AND :last"
    rows: dict[int, dict] = {}

    def row_of(found) -> dict:
        blank = {
            **dict.fromkeys(SUMS, 0),
            "exposed": 0,
            "reach": 0,
            "member_views": 0,
            "budget_spend": None,
            "times": Counter(),
            "repeat": {},
        }
        return rows.setdefault(found["id"], blank)

    sums = ", ".join(f"SUM(t.{name}) AS {name}" for name in SUMS)
    for found in read(sums, "tmi_admin.ad_hourly", hourly, f"GROUP BY {key}"):
        row_of(found).update({name: int(found[name]) for name in SUMS})
    exposure = "tmi_admin.ad_exposure_daily"
    for found in read("t.nth, t.exposed, t.viewable, t.dwell_hist", exposure, daily):
        row = row_of(found)
        times_seen = Counter({int(k): v for k, v in json.loads(found["dwell_hist"]).items()})
        row["exposed"] += found["exposed"]
        row["times"].update(times_seen)
        nth = row["repeat"].setdefault(
            found["nth"], {"exposed": 0, "viewable": 0, "times": Counter()}
        )
        nth["exposed"] += found["exposed"]
        nth["viewable"] += found["viewable"]
        nth["times"].update(times_seen)
    people = "COUNT(DISTINCT t.user_id) AS reach, SUM(t.viewable) AS views"
    for found in read(people, "tmi_admin.ad_reach_daily", daily, f"GROUP BY {key}"):
        row_of(found).update(reach=found["reach"], member_views=int(found["views"]))
    if level == "campaign":
        # 광고를 멈출지 정하는 금액. CPM은 내보낸 횟수로 계산해 리포트의 지출보다 크거나 같다.
        # CPC는 누를 때 뺀 금액이다(serving.charge_click).
        budget = analytics(
            db,
            "SELECT campaign_id AS id, SUM(spend) AS spend FROM tmi_ads.ad_daily_delivery "
            "WHERE delivery_date BETWEEN :first AND :last GROUP BY campaign_id",
            first=times["first"],
            last=times["last"],
        )
        for found in budget:
            if found["id"] in rows:
                rows[found["id"]]["budget_spend"] = int(found["spend"])
    return rows


def _names(db: Session, level: Level, ids: list[int]) -> dict[int, str]:
    if not ids:
        return {}
    sql = {
        "advertiser": "SELECT id, name FROM tmi_ads.advertisers",
        "campaign": "SELECT id, name FROM tmi_ads.ad_campaigns",
        "group": "SELECT g.id, p.name FROM tmi_ads.ad_groups g "
        "JOIN tmi_ads.ad_campaigns p ON p.id = g.campaign_id",
        "creative": "SELECT id, headline AS name FROM tmi_ads.ad_creatives",
    }[level]
    return {row["id"]: row["name"] for row in analytics(db, sql) if row["id"] in ids}


def _present(row_id: int, name: str, row: dict, before: dict | None) -> dict:
    return {
        "id": row_id,
        "name": name,
        "served": row["served"],
        "exposed": row["exposed"],
        "viewable": row["viewable"],
        "viewable_pct": _ratio(row["viewable"], row["exposed"], 100),
        "dwell_p50_ms": _median(row["times"]),
        "clicks": row["clicks"],
        "invalid_clicks": row["invalid_clicks"],
        "ctr_pct": _ratio(row["clicks"], row["viewable"], 100),
        # 전환은 아직 계산하지 않는다. 0으로 보여 주면 성과가 없는 것으로 읽힌다.
        "conversions": None,
        "cvr_pct": None,
        "spend": row["spend"],
        "budget_spend": row["budget_spend"],
        "cpm": _ratio(row["spend"], row["viewable"], 1000),
        "cpc": _ratio(row["spend"], row["clicks"]),
        "reach": row["reach"],
        "frequency": _ratio(row["member_views"], row["reach"]),
        # 같은 회원이 하루에 몇 번째로 봤는지에 따른 변화(광고 피로도). 5는 5번째 이상이다.
        "repeat": [
            {
                "nth": nth,
                "exposed": seen["exposed"],
                "viewable_pct": _ratio(seen["viewable"], seen["exposed"], 100),
                "dwell_p50_ms": _median(seen["times"]),
            }
            for nth, seen in sorted(row["repeat"].items())
        ],
        "previous": before
        and {
            "viewable": before["viewable"],
            "clicks": before["clicks"],
            "ctr_pct": _ratio(before["clicks"], before["viewable"], 100),
            "spend": before["spend"],
        },
    }


def _missing_days(db: Session, first: date, last: date) -> tuple[list[str], str | None]:
    """집계하지 않은 날과 마지막 집계 시각. 빠진 날이 있으면 숫자가 실제보다 작다."""
    done = analytics(
        db,
        "SELECT partition_dt AS day, MAX(ended_at) AS ended_at FROM tmi_admin.pipeline_runs "
        "WHERE job = :job AND status = 'success' AND partition_dt BETWEEN :first AND :last "
        "GROUP BY partition_dt",
        job=JOB,
        first=first,
        last=last,
    )
    days = {str(row["day"]) for row in done}
    every = [str(first + timedelta(days=n)) for n in range((last - first).days + 1)]
    latest = max((row["ended_at"] for row in done), default=None)
    return [day for day in every if day not in days], latest and f"{latest.isoformat()}Z"


def report(db: Session, w: Interval, level: Level, row_id: int | None) -> dict:
    current = _measure(db, level, row_id, w.start, w.end)
    before = _measure(db, level, row_id, w.previous_start, w.previous_end)
    names = _names(db, level, list(current))
    missing, computed_at = _missing_days(db, *_days(w.start, w.end))
    rows = [_present(key, names.get(key, ""), row, before.get(key)) for key, row in current.items()]
    rows.sort(key=lambda row: (-row["viewable"], row["id"]))
    return {
        "level": level,
        "rows": rows,
        "freshness": {"computed_at": computed_at, "missing_days": missing},
    }


def _cell(value):
    """이름이 수식으로 시작하면 엑셀이 실행하지 않게 막는다."""
    if isinstance(value, str) and value[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + value
    return value


def download(db: Session, w: Interval, level: Level, row_id: int | None) -> Response:
    stream = StringIO(newline="")
    writer = csv.writer(stream)
    writer.writerow([title for _, title in CSV_COLUMNS])
    for row in report(db, w, level, row_id)["rows"]:
        writer.writerow([_cell(row[name]) for name, _ in CSV_COLUMNS])
    return Response(
        stream.getvalue().encode("utf-8-sig"),
        media_type="text/csv",
        headers={
            "Content-Disposition": f'attachment; filename="tmi-ads-{level}.csv"',
            "Cache-Control": "no-store",
        },
    )
