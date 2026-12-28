"""광고 소재별 하루 성과 집계 (#259, docs/design/behavior-events.md §9.2).

  python data-pipelines/transforms/ad_performance.py --date 2026-12-22 --mongo
  python data-pipelines/transforms/ad_performance.py --date 2026-12-22 --file day.jsonl

- 광고 이벤트로 ad_hourly, ad_exposure_daily, ad_reach_daily의 그날 행을 모두 바꾼다.
- 하루는 한국 시간 0시부터 24시까지다. 접속 주소는 환경 변수 ANALYTICS_DATABASE_URL,
  MONGODB_URI로 받는다(post_dwell.py와 같다).
- 리포트는 services/admin/backend/tmi_admin/modules/ads/admin/report.py가 이 표들로 만든다.
- 전환은 계산하지 않는다. 클릭한 뒤 7일 동안의 팔로우·좋아요를 연결하는 작업이 따로 필요하다.
"""

import json
from argparse import ArgumentParser
from collections import Counter, defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from fractions import Fraction

from daily import bounds, events_of, insert, no_events, recorded, show, start
from sqlalchemy import text
from sqlalchemy.engine import Connection, Engine

JOB = "ad_performance"
KINDS = ("ad.served", "ad.viewed", "ad.exposed", "ad.clicked")

# 유효 노출(기획서 §4.15, 명세 §4.1): 끊기지 않고 1초, 광고의 절반.
VIEW_MS = 1_000
VIEW_RATIO = 0.5
# 큰 광고는 30%만 보여도 된다. 크기는 화면만 알기 때문에 ad.viewed가 함께 있을 때만 인정한다.
LARGE_RATIO = 0.3
REPEAT_CLICK = timedelta(seconds=30)
MAX_NTH = 5  # 5는 "5번째 이상"

HOURLY = (
    "bucket_start",
    "creative_id",
    "campaign_id",
    "served",
    "viewable",
    "clicks",
    "invalid_clicks",
    "conversions",
    "reach",
    "spend",
    "is_provisional",
)
EXPOSURE = ("stat_date", "creative_id", "nth", "exposed", "viewable", "dwell_hist")
REACH = ("stat_date", "creative_id", "user_id", "viewable")


@dataclass
class Impression:
    """피드에 한 번 들어간 광고. 스크롤해서 다시 봐도 같은 노출이다."""

    creative_id: int
    viewer: int | str  # 회원 번호, 비회원이면 세션
    first: datetime
    visible_ms: int = 0
    long_enough: list[tuple[datetime, float]] = field(default_factory=list)
    reported: bool = False  # 화면이 ad.viewed를 보냈는지

    def viewable_at(self) -> datetime | None:
        """유효 노출이 된 시각. 화면의 신호만 믿지 않고 잰 시간과 비율로 다시 판단한다."""
        need = LARGE_RATIO if self.reported else VIEW_RATIO
        return min((at for at, ratio in self.long_enough if ratio >= need), default=None)


@dataclass
class Day:
    served: Counter = field(default_factory=Counter)  # (시각, 소재)
    impressions: dict[str, Impression] = field(default_factory=dict)
    clicks: list[tuple[datetime, str, int, int | str]] = field(default_factory=list)


def hour_of(at: datetime) -> datetime:
    return at.astimezone(UTC).replace(minute=0, second=0, microsecond=0, tzinfo=None)


def bin_ms(ms: int) -> int:
    """보인 시간의 구간(시작 값). 10초까지 0.25초, 1분까지 1초 단위로 나눈다.

    중앙값은 날짜나 소재끼리 더할 수 없지만 분포는 더할 수 있어, 리포트에서 어느 기간이든 구한다.
    """
    if ms < 10_000:
        return ms // 250 * 250
    return min(60_000, ms // 1000 * 1000)


def collect(events: Iterable[dict], day: date, creatives: set[int]) -> Day:
    found = Day()
    reported: set[str] = set()
    for at, event in events_of(events, day, KINDS):
        kind, payload = event["event_type"], event["payload"]
        creative, impression = payload["creative_id"], payload["impression_id"]
        if creative not in creatives:
            continue
        if kind == "ad.served":
            found.served[hour_of(at), creative] += 1
            continue
        viewer = payload["user_id"] or event["session_id"]
        if kind == "ad.clicked":
            found.clicks.append((at, impression, creative, viewer))
        elif kind == "ad.viewed":
            reported.add(impression)
        else:
            seen = found.impressions.setdefault(impression, Impression(creative, viewer, at))
            seen.first = min(seen.first, at)
            seen.visible_ms += payload["visible_ms"]
            if payload["max_continuous_ms"] >= VIEW_MS:
                seen.long_enough.append((at, payload["max_ratio"]))
    for impression in reported & found.impressions.keys():
        found.impressions[impression].reported = True
    return found


def judge_clicks(clicks: list) -> list[tuple[datetime, int, bool]]:
    """(시각, 소재, 유효한지). 같은 노출의 두 번째 클릭과 30초 안에 다시 누른 것은 무효다."""
    used: set[str] = set()
    last: dict[tuple, datetime] = {}
    judged = []
    for at, impression, creative, viewer in sorted(clicks, key=lambda click: click[:2]):
        before = last.get((creative, viewer))
        valid = impression not in used and (before is None or at - before >= REPEAT_CLICK)
        used.add(impression)
        last[creative, viewer] = at
        judged.append((at, creative, valid))
    return judged


def spend_by_hour(units: Counter, campaigns: dict[int, dict], owner: dict[int, int]) -> Counter:
    """(시각, 소재)별 가상 지출. 캠페인의 하루 합계가 단가 × 횟수와 같고 하루 예산을 넘지 않는다.

    시간마다 따로 반올림하면 합계가 어긋나므로, 누적 금액의 차이를 나눠 넣는다.
    """
    spend: Counter = Counter()
    exact: defaultdict[int, Fraction] = defaultdict(Fraction)
    paid: Counter = Counter()
    for (hour, creative), count in sorted(units.items()):
        campaign = campaigns[owner[creative]]
        price = Fraction(campaign["bid_amount"], 1000 if campaign["bid_type"] == "cpm" else 1)
        exact[campaign["id"]] += count * price
        total = min(int(exact[campaign["id"]]), campaign["daily_budget"])
        spend[hour, creative] = total - paid[campaign["id"]]
        paid[campaign["id"]] = total
    return spend


def summarize(day: date, found: Day, campaigns: dict[int, dict], owner: dict[int, int]) -> dict:
    """표 이름별로 넣을 행."""
    viewable, clicks, invalid = Counter(), Counter(), Counter()
    hourly_reach: defaultdict[tuple, set] = defaultdict(set)
    member_views: Counter = Counter()
    exposure: dict[tuple, dict] = {}
    times: Counter = Counter()
    for seen in sorted(found.impressions.values(), key=lambda i: i.first):
        times[seen.viewer, seen.creative_id] += 1
        nth = min(MAX_NTH, times[seen.viewer, seen.creative_id])
        row = exposure.setdefault(
            (seen.creative_id, nth), {"exposed": 0, "viewable": 0, "hist": Counter()}
        )
        row["exposed"] += 1
        row["hist"][bin_ms(seen.visible_ms)] += 1
        at = seen.viewable_at()
        if at is None:
            continue
        row["viewable"] += 1
        key = (hour_of(at), seen.creative_id)
        viewable[key] += 1
        if isinstance(seen.viewer, int):
            hourly_reach[key].add(seen.viewer)
            member_views[seen.creative_id, seen.viewer] += 1
    for at, creative, valid in judge_clicks(found.clicks):
        (clicks if valid else invalid)[hour_of(at), creative] += 1

    units: Counter = Counter()
    for counter, bid in ((viewable, "cpm"), (clicks, "cpc")):
        for key, count in counter.items():
            if campaigns[owner[key[1]]]["bid_type"] == bid:
                units[key] = count
    spend = spend_by_hour(units, campaigns, owner)
    keys = sorted(set().union(found.served, viewable, clicks, invalid))
    return {
        "ad_hourly": [
            {
                "bucket_start": hour,
                "creative_id": creative,
                "campaign_id": owner[creative],
                "served": found.served[hour, creative],
                "viewable": viewable[hour, creative],
                "clicks": clicks[hour, creative],
                "invalid_clicks": invalid[hour, creative],
                # 전환을 계산하기 전이라 잠정으로 둔다. 리포트는 0이 아니라 빈 값으로 보여 준다.
                "conversions": 0,
                "reach": len(hourly_reach[hour, creative]),
                "spend": spend[hour, creative],
                "is_provisional": True,
            }
            for hour, creative in keys
        ],
        "ad_exposure_daily": [
            {
                "stat_date": day,
                "creative_id": creative,
                "nth": nth,
                "exposed": row["exposed"],
                "viewable": row["viewable"],
                "dwell_hist": json.dumps(dict(sorted(row["hist"].items()))),
            }
            for (creative, nth), row in sorted(exposure.items())
        ],
        "ad_reach_daily": [
            {"stat_date": day, "creative_id": creative, "user_id": user, "viewable": count}
            for (creative, user), count in sorted(member_views.items())
        ],
    }


# ---- 저장 ----


def replace_day(db: Connection, day: date, tables: dict[str, list[dict]]) -> None:
    first, last = (moment.replace(tzinfo=None) for moment in bounds(day))
    db.execute(
        text(
            "DELETE FROM tmi_analytics.ad_hourly "
            "WHERE bucket_start >= :first AND bucket_start < :last"
        ),
        {"first": first, "last": last},
    )
    for table in ("ad_exposure_daily", "ad_reach_daily"):
        db.execute(text(f"DELETE FROM tmi_analytics.{table} WHERE stat_date = :day"), {"day": day})
    for table, columns in (
        ("ad_hourly", HOURLY),
        ("ad_exposure_daily", EXPOSURE),
        ("ad_reach_daily", REACH),
    ):
        insert(db, table, columns, tables[table])


def run(engine: Engine, events: Iterable[dict], day: date) -> dict[str, int]:
    """그날을 다시 계산해 바꾼다. 실패하면 이전 결과가 그대로 남는다.

    단가와 예산은 지금 값을 쓴다. 단가를 바꾼 뒤 지난날을 다시 계산하면 지출이 달라진다.
    """
    with recorded(engine, JOB, day) as record, engine.begin() as db:
        campaigns = {
            row["id"]: dict(row)
            for row in db.execute(
                text("SELECT id, bid_type, bid_amount, daily_budget FROM tmi_ads.ad_campaigns")
            ).mappings()
        }
        owner = dict(
            db.execute(
                text(
                    "SELECT c.id, g.campaign_id FROM tmi_ads.ad_creatives c "
                    "JOIN tmi_ads.ad_groups g ON g.id = c.ad_group_id"
                )
            )
            .tuples()
            .all()
        )
        found = collect(events, day, owner.keys())
        if not (found.served or found.impressions or found.clicks):
            raise no_events(day)
        tables = summarize(day, found, campaigns, owner)
        replace_day(db, day, tables)
        record["rows"] = sum(map(len, tables.values()))
    hourly = tables["ad_hourly"]
    return {
        name: sum(row[column] for row in hourly)
        for name, column in (
            ("내보냄", "served"),
            ("유효 노출", "viewable"),
            ("클릭", "clicks"),
            ("무효 클릭", "invalid_clicks"),
            ("지출", "spend"),
        )
    }


def main() -> None:
    args, engine, events = start(ArgumentParser(description="광고 소재별 하루 성과 집계"), KINDS)
    show(args.date, run(engine, events, args.date))


if __name__ == "__main__":
    main()
