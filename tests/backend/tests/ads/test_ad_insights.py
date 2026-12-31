"""광고주와 관리자가 보는 광고 성과 (요청서 4). ad_mart의 저장 함수로 넣고 두 API로 읽는다."""

from datetime import date, timedelta

import ad_mart
import pytest
from sqlalchemy import event, text
from sqlalchemy.orm import Session

from tests.ads.test_self_serve import (  # noqa: F401
    BASE,
    SITE,
    ads_on,
    advertiser,
    boss,
    brand,
    copy,
    made,
    manager,
    ok,
    operator,
    site,
)
from tests.batch import make, rows
from tmi_admin.modules.ads.admin import mart
from tmi_advertiser.modules.ads import insights

DAY = date(2026, 12, 27)
MART = BASE + "/ads/reports/mart"
SAME = {  # 관리자의 이름 → 광고주의 이름
    "invalid": "invalid_clicks",
    "repeated": "repeat_clicks",
    "duplicated": "duplicate_clicks",
    "reversed": "reversed_clicks",
} | {
    name: name
    for name in (
        "served exposed viewable ctr clicks hides conversions follows likes spend cvr cpa final "
        "fatigue"
    ).split()
}


@pytest.fixture
def store(engine, tmp_path):
    """SQLite에 스키마 이름을 붙인다. 분석 표의 열은 설치 SQL에서 가져온다."""

    def attach(connection, _record) -> None:
        for name in ("tmi", "tmi_ads"):
            connection.execute(f"ATTACH '{engine.url.database}' AS {name}")
        connection.execute(f"ATTACH '{tmp_path / 'analytics.db'}' AS tmi_admin")

    event.listen(engine, "connect", attach)
    engine.dispose()
    with engine.begin() as db:
        make(db, "tmi_admin.activity_hourly", key="bucket_start, metric, dimension")
        make(db, "tmi_admin.ad_reach_daily")
    return engine


@pytest.fixture
def pair(store, site, made) -> tuple[int, int]:  # noqa: F811
    """같은 그룹의 소재 A와 B."""
    url = f"{SITE}/ad-groups/{made[1]}/creatives"
    second = ok(site.post(url, json=copy(name="소재 B")), 201)["creative_id"]
    return made[2], second


def daily(creative: int, **more) -> dict:
    zero = dict.fromkeys(ad_mart.SHOWN, 0)
    return (
        zero
        | {
            "creative_id": creative,
            "is_virtual": False,
            "is_conversion_final": True,
        }
        | more
    )


def tired(creative: int, first=(100, 90), fourth=(40, 16), fifth=(20, 8), virtual=False) -> list:
    return [
        {"creative_id": creative, "is_virtual": virtual, "nth": nth}
        | {"exposed": exposed, "viewable": viewable}
        for nth, (exposed, viewable) in ((1, first), (2, (60, 50)), (4, fourth), (5, fifth))
    ]


def save(engine, day: date, daily_rows=(), fatigue=()) -> None:
    ad_mart.publish(engine, day, ad_mart.shown_rows(day, daily_rows, fatigue))


def mine(site, first: date, last: date, **more) -> dict:  # noqa: F811
    period = {"from": str(first), "to": str(last + timedelta(days=1))}
    return ok(site.get(f"{SITE}/reports/insights", params=period | {"audience": "real"} | more))


def theirs(boss, first: date, last: date, **more) -> dict:  # noqa: F811
    period = {
        "from": f"{first - timedelta(days=1)}T15:00:00Z",
        "to": f"{last}T15:00:00Z",
        "level": "creative",
    }
    return ok(boss.get(MART, params=period | more))


A = {
    "served": 220, "exposed": 220, "viewable": 200, "clicks": 20, "spend": 2000,
    "conversions": 4, "follow_conversions": 1, "like_conversions": 3, "net_charges": 20,
    "repeat_clicks": 5, "duplicate_clicks": 2, "reversed_clicks": 1, "hides": 3,
    "interest_matches": 60, "known_matches": 200,
}  # fmt: skip
B = {
    "served": 200, "exposed": 190, "viewable": 180, "clicks": 9, "spend": 900,
    "conversions": 6, "follow_conversions": 6, "net_charges": 9,
}  # fmt: skip


def test_both_pages_tell_the_same_story(store, pair, site, boss, made):  # noqa: F811
    a, b = pair
    save(store, DAY, [daily(a, **A), daily(b, **B)], tired(a))
    save(store, DAY + timedelta(days=1), [daily(b, **B, is_conversion_final=False)])
    last = DAY + timedelta(days=1)
    data, admin = mine(site, DAY, last), theirs(boss, DAY, last)

    ours = {row["id"]: row for row in data["items"]}
    assert {(row["campaign_id"], row["ad_group_id"]) for row in data["items"]} == {made[:2]}
    assert ours[a]["name"] == "소재 A" and ours[b]["name"] == "소재 B"
    assert ours[a]["clicks"] > ours[b]["clicks"] and ours[a]["follows"] == 1
    assert ours[b]["follows"] == 12 and ours[b]["likes"] == 0
    assert ours[a]["invalid_clicks"] == 8 and ours[a]["spend"] == 2000
    assert (ours[a]["ctr"], ours[a]["cvr"], ours[a]["cpa"]) == (10, 20, 500)
    # 네 번째부터는 60번 가운데 24번(40%), 처음은 90%다.
    assert ours[a]["fatigue"] == {"drop_pct": 55.6, "review": True, "days": 2}
    assert ours[b]["fatigue"] is None
    assert ours[a]["final"] and not ours[b]["final"] and not data["total"]["final"]
    assert data["since"] == admin["since"] == str(DAY)
    assert data["final_until"] == admin["final_until"] == str(DAY)

    trend = [(day["clicks"], day["follows"], day["likes"], day["final"]) for day in admin["daily"]]
    assert trend == [(29, 7, 3, True), (9, 6, 0, False)]
    assert sum(day["spend"] for day in admin["daily"]) == admin["total"]["spend"] == 3800

    pairs = [(ours[row["id"]], row) for row in admin["rows"]] + [(data["total"], admin["total"])]
    assert len(pairs) == 3
    for own, row in pairs:
        assert {here: row[here] for here in SAME} == {
            here: own[there] for here, there in SAME.items()
        }
    row = next(row for row in admin["rows"] if row["id"] == a)
    assert row["recorded_clicks"] == 28 and row["match_rate"] == 30 and row["cpc"] == 100
    assert row["review_count"] is None and row["fatigue_drop"] == 55.6


@pytest.mark.parametrize("level", ["advertiser", "campaign", "group"])
def test_grouping_adds_up(store, pair, site, boss, made, level):  # noqa: F811
    a, b = pair
    save(store, DAY, [daily(a, **A), daily(b, **B)], tired(a))
    (row,) = theirs(boss, DAY, DAY, level=level)["rows"]
    assert row["clicks"] == 29 and row["follows"] == 7 and row["name"]
    (campaign,) = mine(site, DAY, DAY, group_by="campaign")["items"]
    (day,) = mine(site, DAY, DAY, group_by="day")["items"]
    assert campaign["id"] == made[0] and "creative_id" not in campaign
    assert day["id"] is None and day["date"] == str(DAY)
    assert campaign["clicks"] == day["clicks"] == 29 and campaign["spend"] == day["spend"] == 2900


def test_both_pages_use_the_names_the_batch_writes():
    """이름은 ad_mart.py의 SHOWN과 BANDS가 기준이다. 읽는 두 곳이 어긋나면 값이 조용히 빈다."""
    written = {*ad_mart.SHOWN, *ad_mart.BANDS}
    assert set(mart.COUNTS) == written and set(insights.COUNTS) < written
    assert set(mart.TREND) < written
    for module in (mart, insights):
        assert module.DONE == f"metric = '{ad_mart.DONE}' AND dimension = 'done'"
    assert set(mart.Audience.__args__) == set(ad_mart.AUDIENCE.values())
    assert set(insights.Audience.__args__) == {"real", "virtual"}
    assert mart.MIN_EXPOSED == insights.MIN_EXPOSED


def test_going_down_from_an_advertiser(store, pair, site, boss, made, advertiser):  # noqa: F811
    a, b = pair
    save(store, DAY, [daily(a, **A), daily(b, **B), daily(b + 1000, **B)], tired(a))
    everything = theirs(boss, DAY, DAY, level="campaign")
    assert everything["parent"] is None and everything["total"]["clicks"] == 38
    for level, parent, name in (
        ("campaign", advertiser, "브랜드"),
        ("group", made[0], "겨울 신상품"),
        ("creative", made[1], "모든 회원"),
    ):
        data = theirs(boss, DAY, DAY, level=level, parent_id=parent)
        assert data["parent"] == {"id": parent, "name": name}
        assert data["total"]["clicks"] == data["daily"][0]["clicks"] == 29
    period = {"from": "2026-12-26T15:00:00Z", "to": "2026-12-27T15:00:00Z", "parent_id": 999_999}
    assert boss.get(MART, params=period).status_code == 404
    assert boss.get(MART, params=period | {"level": "advertiser"}).status_code == 422


def test_only_my_creatives(store, pair, site, boss, brand, client, advertiser):  # noqa: F811
    a, _ = pair
    stranger = a + 1000
    save(store, DAY, [daily(a, **A), daily(stranger, **B)])
    # 남의 번호를 보내도 로그인한 광고주의 소재만 읽는다.
    data = mine(site, DAY, DAY, advertiser_id=advertiser + 1, creative_id=stranger)
    assert [row["id"] for row in data["items"]] == [a]
    assert data["total"]["clicks"] == 20
    period = {"from": str(DAY), "to": str(DAY + timedelta(days=1))}
    assert client.get(f"{SITE}/reports/insights", params=period).status_code in (401, 404)


def test_another_advertiser_gets_nothing(store, pair):
    save(store, DAY, [daily(pair[0], **A)])
    with Session(store) as db:
        data = insights.read(db, 999_999, DAY, DAY, "creative", "real")
    assert data["state"] == "ready" and data["items"] == [] and data["total"] is None


def test_days_before_the_first_one_are_not_missing(store, pair, site, boss):  # noqa: F811
    """30일을 골라도 자료가 있는 날만으로 피로도를 본다. 사이에 빠진 날은 알린다."""
    a, _ = pair
    for back in (0, 1, 3):
        save(store, DAY + timedelta(days=back), [daily(a, **A)], tired(a, (20, 18), (20, 8)))
    first, last = DAY - timedelta(days=20), DAY + timedelta(days=3)
    hole = [str(DAY + timedelta(days=2))]
    for data in (mine(site, first, last), theirs(boss, first, last)):
        assert data["state"] == "partial" and data["missing_days"] == hole
        assert data["since"] == str(DAY) and data["final_until"] == str(DAY + timedelta(days=1))
        assert data["total"]["fatigue"] == {"drop_pct": 55.6, "review": True, "days": 3}
        assert not data["total"]["final"]
    before = DAY - timedelta(days=5)
    for data in (mine(site, before, before), theirs(boss, before, before)):
        assert data["state"] == "missing" and data["total"] is None and data["missing_days"] == []


@pytest.mark.parametrize("counted", [True, False])
def test_today_is_added_when_counted(store, pair, site, boss, monkeypatch, counted):  # noqa: F811
    """오늘의 잠정값이 있으면 더하고 집계 중으로 두고, 없으면 빠진 날로 치지 않는다."""
    a, _ = pair
    now = DAY + timedelta(days=1)
    for module in (mart, insights):
        monkeypatch.setattr(module, "today", lambda: now)
    save(store, DAY, [daily(a, **A)], tired(a))
    if counted:
        save(store, now, [daily(a, **A, is_conversion_final=False)])
    for data in (mine(site, DAY, now), theirs(boss, DAY, now)):
        assert data["state"] == "ready" and data["missing_days"] == []
        assert data["through"] == str(now if counted else DAY)
        assert data["final_until"] == str(DAY)
        assert data["total"]["clicks"] == (40 if counted else 20)
        assert data["total"]["final"] is not counted
    days = mine(site, DAY, now, group_by="day")["items"]
    assert [row["final"] for row in days] == ([False, True] if counted else [True])
    # 광고가 나가지 않은 오늘도 아직 끝나지 않은 날이다.
    if counted:
        save(store, now)
        assert mine(site, DAY, now)["final_until"] == str(DAY)
        assert not theirs(boss, DAY, now)["daily"][-1]["final"]


def test_too_few_views_give_no_advice(store, pair, site):  # noqa: F811
    a, b = pair
    few = tired(a, (49, 45), (60, 6))
    edge = tired(b, (50, 40), (50, 28), (0, 0))  # 정확히 30% 낮으면 아직 아니다.
    save(store, DAY, [daily(a, **A), daily(b, **B)], few + edge)
    found = {row["id"]: row["fatigue"] for row in mine(site, DAY, DAY)["items"]}
    assert found[a] is None and found[b] == {"drop_pct": 30.0, "review": False, "days": 1}


def test_unknown_money_is_not_zero(store, pair, site, boss):  # noqa: F811
    a, b = pair
    save(store, DAY, [daily(a, **A | {"spend": None}), daily(b, **B | {"spend": 0})])
    data = mine(site, DAY, DAY)
    assert {row["id"]: row["spend"] for row in data["items"]} == {a: None, b: 0}
    assert data["total"]["spend"] is None and data["total"]["cpa"] is None
    assert theirs(boss, DAY, DAY)["total"]["net_charges"] is None


def test_virtual_members_stay_apart(store, pair, site, boss):  # noqa: F811
    a, _ = pair
    virtual = daily(a, **B, is_virtual=True)
    save(store, DAY, [daily(a, **A), virtual, daily(a, served=3, is_virtual=None)])
    with store.begin() as db:
        for user, viewable in ((1, 3), (2, 1)):
            values = {"day": str(DAY), "creative": a, "user": user, "viewable": viewable}
            db.execute(
                text(
                    "INSERT INTO tmi_admin.ad_reach_daily VALUES (:day,:creative,:user,:viewable)"
                ),
                values,
            )
    assert mine(site, DAY, DAY)["total"]["clicks"] == 20
    real = theirs(boss, DAY, DAY)["total"]
    assert (real["reach"], real["frequency"]) == (2, 2)
    other = theirs(boss, DAY, DAY, audience="virtual")["total"]
    period = {"from": str(DAY), "to": str(DAY + timedelta(days=1))}
    chosen = ok(site.get(f"{SITE}/reports/insights", params=period))  # 고르지 않으면 가상 회원
    assert chosen["audience"] == "virtual" and chosen["total"]["clicks"] == other["clicks"]
    assert other["clicks"] == 9 and other["reach"] is None and other["frequency"] is None
    assert theirs(boss, DAY, DAY, audience="unknown")["total"]["served"] == 3


def test_the_page_knows_when_the_other_side_has_data(store, pair, site):  # noqa: F811
    a, _ = pair
    save(store, DAY, [daily(a, **A), daily(a + 1000, **B, is_virtual=True)])
    save(store, DAY + timedelta(days=1), [daily(a, served=3, is_virtual=None)])
    real, virtual = (mine(site, DAY, DAY, audience=name) for name in ("real", "virtual"))
    assert real["items"] and not real["other_has_data"]  # 남의 가상 회원 자료는 알리지 않는다.
    assert virtual["items"] == [] and virtual["other_has_data"]
    after = DAY + timedelta(days=1)  # 구분할 수 없는 기록은 어느 쪽에도 내지 않는다.
    assert mine(site, after, after)["items"] == []
    url, period = f"{SITE}/reports/insights", {"from": str(DAY), "to": str(after)}
    assert site.get(url, params=period | {"audience": "unknown"}).status_code == 422


def test_saving_again_replaces_only_its_own_rows(store):
    bucket = ad_mart.bounds(DAY)[0].replace(tzinfo=None)
    other = {"bucket_start": bucket, "metric": "sessions", "dimension": "all", "value": 7}
    other |= {"is_provisional": False, "computed_at": bucket}
    ad_mart.publish(store, DAY, [other])
    save(store, DAY, [daily(1, **A)], tired(1))
    save(store, DAY, [daily(1, served=5)])
    found = {row["metric"]: row["value"] for row in rows(store, "activity_hourly")}
    assert found == {"sessions": 7, "ad_mart_served": 5, "ad_mart_spend": 0, "ad_mart_days": 2}


def test_broken_storage_and_rights(engine, site, boss, operator):  # noqa: F811
    """표나 권한이 아직 없어도 화면의 나머지는 보여야 한다."""
    for data in (mine(site, DAY, DAY), theirs(boss, DAY, DAY)):
        assert data["state"] == "unavailable" and data["total"] is None
    period = {"from": "2026-12-26T15:00:00Z", "to": "2026-12-27T15:00:00Z"}
    assert operator.get(MART, params=period).status_code == 403
