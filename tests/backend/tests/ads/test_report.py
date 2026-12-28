"""광고 성과 집계와 리포트 (#259)."""

import json
import random
import sys
from collections import Counter, defaultdict
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from statistics import median
from uuid import UUID, uuid4

import pytest
from sqlalchemy import event, text
from sqlalchemy.orm import Session

from tests.helpers import set_user
from tmi_admin.db.base import utcnow
from tmi_admin.modules.accounts.models import User
from tmi_admin.modules.ads.admin import report
from tmi_admin.modules.ads.models import (
    AdCampaign,
    AdCreative,
    AdDailyDelivery,
    AdGroup,
    Advertiser,
)

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "data-pipelines/transforms"))
import ad_performance as ads  # noqa: E402

DAY = date(2026, 12, 22)
NOON = datetime(2026, 12, 22, 3, tzinfo=UTC)  # 한국 시간 낮 12시
PERIOD = {"from": "2026-12-21T15:00:00Z", "to": "2026-12-22T15:00:00Z"}
URL = "/api/admin/ads/reports"


def sql_columns(path: str, table: str) -> list[str]:
    source = (ROOT / "database" / path).read_text(encoding="utf-8")
    body = source.split(f"`{table}` (", 1)[1].split("PRIMARY KEY", 1)[0]
    return [line.split("`")[1] for line in body.splitlines() if line.startswith("    `")]


@pytest.fixture
def store(engine, tmp_path, monkeypatch):
    """SQLite에 분석 DB를 붙인다. 표의 열은 실제 SQL에서 가져와 코드와 어긋나면 실패한다."""

    def attach(connection, _record) -> None:
        connection.execute(f"ATTACH '{engine.url.database}' AS tmi")
        connection.execute(f"ATTACH '{engine.url.database}' AS tmi_ads")
        connection.execute(f"ATTACH '{tmp_path / 'analytics.db'}' AS tmi_analytics")

    event.listen(engine, "connect", attach)
    engine.dispose()
    with engine.begin() as db:
        for table, path, columns in (
            ("ad_hourly", "schema/install.sql", ads.HOURLY),
            ("ad_exposure_daily", "migrations/018_ad_performance.sql", ads.EXPOSURE),
            ("ad_reach_daily", "migrations/018_ad_performance.sql", ads.REACH),
        ):
            assert tuple(sql_columns(path, table)) == columns
            db.execute(text(f"CREATE TABLE tmi_analytics.{table} ({', '.join(columns)})"))
        db.execute(
            text(
                "CREATE TABLE tmi_analytics.pipeline_runs (id INTEGER PRIMARY KEY, job, "
                "partition_dt, is_backfill, status, rows_written, started_at, ended_at)"
            )
        )

    def read(db, sql, **params) -> list[dict]:
        rows = [dict(row) for row in db.execute(text(sql), params).mappings()]
        for row in rows:
            if row.get("ended_at"):
                row["ended_at"] = datetime.fromisoformat(row["ended_at"])
        return rows

    monkeypatch.setattr(report, "analytics", read)
    return engine


@pytest.fixture
def creatives(store, staff_client) -> list[int]:
    """CPM 캠페인(소재 둘)과 CPC 캠페인(소재 하나)."""
    set_user(store, "tester1", role="admin")
    now = utcnow()
    made = []
    with Session(store) as db:
        owner = db.query(User).one().id
        advertiser = Advertiser(name="브랜드", profile_user_id=owner, created_by=owner)
        advertiser.status = "active"
        db.add(advertiser)
        db.flush()
        for name, bid, amount, headlines in (
            ("=겨울 공모전", "cpm", 1500, ("하나", "둘")),
            ("필름 할인", "cpc", 70, ("셋",)),
        ):
            campaign = AdCampaign(
                advertiser_id=advertiser.id,
                name=name,
                objective="traffic",
                bid_type=bid,
                bid_amount=amount,
                daily_budget=100_000,
                total_budget=1_000_000,
                starts_at=now,
                ends_at=now + timedelta(days=9),
                status="active",
                review_status="approved",
                created_by=owner,
            )
            db.add(campaign)
            db.flush()
            group = AdGroup(
                campaign_id=campaign.id, placement="feed", use_interest=False, status="active"
            )
            db.add(group)
            db.flush()
            for headline in headlines:
                creative = AdCreative(
                    ad_group_id=group.id, headline=headline, body="", landing_type="profile"
                )
                db.add(creative)
                db.flush()
                made.append(creative.id)
        db.commit()
    return made


def one(kind: str, creative: int, impression: str, at: datetime = NOON, user=1, **more) -> dict:
    stamp = at.astimezone(UTC).replace(tzinfo=None).isoformat(timespec="milliseconds") + "Z"
    ids = {"creative_id": creative, "campaign_id": 0, "impression_id": impression, "user_id": user}
    message = {"event_id": str(uuid4()), "event_type": kind, "occurred_at": stamp}
    if kind != "ad.served":
        message["session_id"] = "0c9f0000-s"
    return message | {"payload": ids | more}


def exposed(creative, impression, ms, longest=None, ratio=1.0, **more) -> dict:
    longest = ms if longest is None else longest
    values = {"visible_ms": ms, "max_continuous_ms": longest, "max_ratio": ratio}
    return one("ad.exposed", creative, impression, **more, **values)


def rows(api, **params) -> dict[int, dict]:
    response = api.get(URL, params=PERIOD | params)
    assert response.status_code == 200, response.text
    return {row["id"]: row for row in response.json()["rows"]}


# ---- 유효 노출과 클릭 판정 ----


@pytest.mark.parametrize(
    ("events", "viewable"),
    [
        ([exposed(1, "a", 600), exposed(1, "a", 600)], 0),  # 0.6초씩 두 번
        ([exposed(1, "a", 1500, longest=999)], 0),  # 합치면 넘지만 끊겼음
        ([exposed(1, "a", 1000)], 1),
        ([exposed(1, "a", 3000), exposed(1, "a", 3000)], 1),  # 다시 봐도 한 번
        ([exposed(1, "a", 3000, ratio=0.49)], 0),
        ([one("ad.viewed", 1, "a", visible_ms=1000)], 0),  # 화면의 신호만 있음
        ([one("ad.viewed", 1, "a", visible_ms=1000), exposed(1, "a", 500)], 0),
        ([one("ad.viewed", 1, "a", visible_ms=1000), exposed(1, "a", 1000, ratio=0.3)], 1),
        ([one("ad.viewed", 1, "a", visible_ms=1000), exposed(1, "a", 1000, ratio=0.29)], 0),
    ],
)
def test_viewable_is_judged_again(events, viewable):
    found = ads.collect(events, DAY, {1})
    assert sum(i.viewable_at() is not None for i in found.impressions.values()) == viewable


def test_repeated_clicks_are_invalid():
    def click(second, impression, creative=1, user=1):
        at = NOON + timedelta(seconds=second)
        return one("ad.clicked", creative, impression, at, user)

    found = ads.collect(
        [
            click(0, "a"),
            click(40, "a"),  # 같은 노출을 다시 누름
            click(60, "b"),  # 다른 노출이지만 20초 만에 누름
            click(90, "c"),  # 30초 뒤
            click(91, "d", creative=2),  # 다른 광고
            click(92, "e", user=2),  # 다른 사람
        ],
        DAY,
        {1, 2},
    )
    assert [valid for _, _, valid in ads.judge_clicks(found.clicks)] == [
        True, False, False, True, True, True,
    ]  # fmt: skip


def test_spend_adds_up_and_stops_at_budget():
    campaigns = {7: {"id": 7, "bid_type": "cpm", "bid_amount": 1500, "daily_budget": 10}}
    hours = [NOON + timedelta(hours=n) for n in range(4)]
    units = Counter({(hour, 1): 1 for hour in hours[:3]})
    # 한 번에 1.5포인트. 시간마다 버리면 3이지만 합계는 4.5를 버린 4다.
    assert list(ads.spend_by_hour(units, campaigns, {1: 7}).values()) == [1, 2, 1]
    units[hours[3], 1] = 100
    assert ads.spend_by_hour(units, campaigns, {1: 7}).total() == 10


# ---- 집계 → 리포트 ----


def random_day(creatives: list[int], seed: int = 1) -> list[dict]:
    rng = random.Random(seed)
    events = []
    for _ in range(3000):
        creative, user = rng.choice(creatives), rng.randint(1, 200)
        impression = str(UUID(int=rng.getrandbits(128)))
        at = NOON + timedelta(seconds=rng.uniform(-11 * 3600, 11 * 3600))
        events.append(one("ad.served", creative, impression, at, user))
        if rng.random() < 0.2:
            continue
        for again in range(rng.choice((1, 1, 1, 2))):
            ms = int(rng.lognormvariate(7.3, 1))
            seen = at + timedelta(seconds=30 * (again + 1))
            longest = int(ms * rng.choice((1, 1, 0.6)))
            ratio = round(rng.uniform(0.2, 1), 2)
            events.append(exposed(creative, impression, ms, longest, ratio, at=seen, user=user))
            if longest >= 1000 and rng.random() < 0.7:
                events.append(one("ad.viewed", creative, impression, seen, user, visible_ms=1000))
        for _ in range(rng.choice((0, 0, 0, 0, 1, 2))):
            click = at + timedelta(seconds=rng.uniform(31, 90))
            events.append(one("ad.clicked", creative, impression, click, user))
    rng.shuffle(events)
    return events + rng.sample(events, 200)  # 같은 이벤트가 두 번 온 경우


def recount(events: list[dict], mine: set[int]) -> dict:
    """집계 코드를 쓰지 않고 이벤트를 하나씩 다시 센다."""
    unique = {e["event_id"]: e for e in events if e["payload"]["creative_id"] in mine}.values()
    by = defaultdict(list)
    for e in unique:
        by[e["event_type"]].append(e)
    reported = {e["payload"]["impression_id"] for e in by["ad.viewed"]}
    ms, good, people = Counter(), {}, set()
    for e in by["ad.exposed"]:
        p = e["payload"]
        ms[p["impression_id"]] += p["visible_ms"]
        enough = 0.3 if p["impression_id"] in reported else 0.5
        if p["max_continuous_ms"] >= 1000 and p["max_ratio"] >= enough:
            good[p["impression_id"]] = p["user_id"]
    people = set(good.values())
    clicks = sorted(by["ad.clicked"], key=lambda e: e["occurred_at"])
    valid = 0
    for n, e in enumerate(clicks):
        p, at = e["payload"], datetime.fromisoformat(e["occurred_at"])
        earlier = [c for c in clicks[:n] if c["payload"]["user_id"] == p["user_id"]]
        same = any(c["payload"]["impression_id"] == p["impression_id"] for c in earlier)
        near = any(
            c["payload"]["creative_id"] == p["creative_id"]
            and (at - datetime.fromisoformat(c["occurred_at"])).total_seconds() < 30
            for c in earlier
        )
        valid += not (same or near)
    return {
        "served": len(by["ad.served"]),
        "exposed": len(ms),
        "viewable": len(good),
        "clicks": valid,
        "invalid_clicks": len(clicks) - valid,
        "reach": len(people),
        "median": median(ms.values()),
    }


def test_report_equals_direct_count(store, creatives, staff_client):
    events = random_day([*creatives, 999])  # 999는 없는 소재
    ads.run(store, events, DAY)
    for level, sets in (
        ("creative", {c: {c} for c in creatives}),
        ("campaign", {1: set(creatives[:2]), 2: {creatives[2]}}),
    ):
        got = rows(staff_client, level=level)
        assert got.keys() == sets.keys()
        for key, mine in sets.items():
            row, want = got[key], recount(events, mine)
            middle = want.pop("median")
            assert {name: row[name] for name in want} == want, (level, key)
            assert abs(row["dwell_p50_ms"] - middle) <= 125
            assert row["viewable_pct"] == round(want["viewable"] / want["exposed"] * 100, 2)
            assert row["ctr_pct"] == round(want["clicks"] / want["viewable"] * 100, 2)
            assert sum(step["exposed"] for step in row["repeat"]) == want["exposed"]
            cpm = creatives.index(min(mine)) < 2
            if level == "campaign":
                units = want["viewable"] * 1.5 if cpm else want["clicks"] * 70
                assert row["spend"] == int(units)


def test_running_twice_gives_same_result(store, creatives, staff_client):
    events = random_day(creatives)
    ads.run(store, events, DAY)
    first = rows(staff_client, level="creative")
    ads.run(store, events, DAY)
    assert rows(staff_client, level="creative") == first
    with pytest.raises(SystemExit):
        ads.run(store, [], DAY)
    assert rows(staff_client, level="creative") == first


def test_people_are_not_added_up_over_days(store, creatives, staff_client):
    """사흘 연속 본 사람은 도달 1명이다. 비교 기간과 빠진 날도 확인한다."""
    creative = creatives[0]
    for n in range(3):
        at = NOON - timedelta(days=n)
        day_events = [exposed(creative, f"{n}-{k}", 2000, at=at) for k in range(n + 1)]
        ads.run(store, day_events, DAY - timedelta(days=n))
    week = {"from": "2026-12-18T15:00:00Z", "level": "creative"}
    row = rows(staff_client, **week)[creative]
    assert (row["viewable"], row["reach"], row["frequency"]) == (6, 1, 6.0)
    assert [(s["nth"], s["exposed"]) for s in row["repeat"]] == [(1, 3), (2, 2), (3, 1)]

    body = staff_client.get(URL, params=PERIOD | week).json()
    assert body["freshness"]["missing_days"] == ["2026-12-19"]
    assert body["freshness"]["computed_at"].endswith("Z")
    today = rows(staff_client, level="creative")[creative]
    assert (today["viewable"], today["previous"]["viewable"]) == (1, 2)


def test_empty_denominators_are_null(store, creatives, staff_client):
    cpc = creatives[2]
    ads.run(store, [one("ad.served", cpc, "a"), one("ad.clicked", cpc, "a")], DAY)
    row = rows(staff_client, level="creative", id=cpc)[cpc]
    assert (row["served"], row["clicks"], row["spend"], row["cpc"]) == (1, 1, 70, 70.0)
    for name in ("viewable_pct", "ctr_pct", "cpm", "frequency", "dwell_p50_ms", "previous"):
        assert row[name] is None, name
    assert (row["conversions"], row["cvr_pct"]) == (None, None)
    assert rows(staff_client, level="creative", id=creatives[0]) == {}


def test_budget_money_is_shown_beside_spend(store, creatives, staff_client):
    with Session(store) as db:
        for day, hour in ((22, 9), (22, 10), (21, 9)):
            row = AdDailyDelivery(campaign_id=1, delivery_date=date(2026, 12, day), hour=hour)
            row.served, row.spend = 4, 6
            db.add(row)
        db.commit()
    ads.run(store, [exposed(creatives[0], str(n), 2000) for n in range(4)], DAY)
    row = rows(staff_client)[1]
    assert (row["spend"], row["budget_spend"]) == (6, 12)
    assert rows(staff_client, level="group")[1]["budget_spend"] is None


# ---- 권한, 기간, CSV ----


def test_roles_and_period(store, creatives, staff_client, admin_client):
    for role, status, export in (
        ("admin", 200, 200),
        ("ad_manager", 200, 200),
        ("analyst", 200, 403),
        ("operator", 403, 403),
        ("member", 403, 403),
    ):
        set_user(store, "tester1", role=role)
        assert staff_client.get(URL, params=PERIOD).status_code == status, role
        assert staff_client.get(f"{URL}/export", params=PERIOD).status_code == export, role
    assert admin_client.get(URL, params=PERIOD).status_code == 401
    set_user(store, "tester1", role="admin")
    for changes in ({"from": "2026-12-22T00:00:00Z"}, {"level": "user"}, {"id": 0}):
        assert staff_client.get(URL, params=PERIOD | changes).status_code == 422, changes


def test_csv(store, creatives, staff_client):
    ads.run(store, [exposed(creatives[0], str(n), 2000) for n in range(60)], DAY)
    response = staff_client.get(f"{URL}/export", params=PERIOD)
    title, line = response.content.decode("utf-8-sig").splitlines()
    assert title.startswith("번호,이름,내보냄,화면에 나타남,유효 노출")
    # 이름이 =로 시작하면 엑셀이 수식으로 실행하지 않게 '를 붙인다. 빈 값은 비워 둔다.
    assert line == "1,'=겨울 공모전,0,60,60,100.0,2125,0,0,0.0,90,,1500.0,,1,60.0"
    assert 'filename="tmi-ads-campaign.csv"' in response.headers["content-disposition"]


def test_histogram_bins():
    assert [ads.bin_ms(ms) for ms in (0, 249, 250, 9_999, 10_000, 59_999, 60_000, 9**9)] == [
        0, 0, 250, 9_750, 10_000, 59_000, 60_000, 60_000,
    ]  # fmt: skip
    assert json.loads(json.dumps({250: 1})) == {"250": 1}
