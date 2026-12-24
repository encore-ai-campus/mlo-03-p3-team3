"""CPC 광고의 클릭 비용 (#286). 광고를 받고, 누르고, 예산이 차면 멈추는 흐름을 API로 확인한다."""

import sys
from datetime import timedelta
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import event, select, update
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from tests.ads.test_serving import ads, ads_on, brand, make_ad, rows  # noqa: F401
from tests.helpers import signed_up
from tmi_sns.db.base import utcnow
from tmi_sns.modules.ads import serving
from tmi_sns.modules.ads.models import AdCampaign, AdClick, AdDailyDelivery

sys.path.insert(0, str(Path(__file__).resolve().parents[4] / "data-pipelines/transforms"))
import ad_performance  # noqa: E402

CPC = {"bid_type": "cpc", "bid_amount": 100, "cap": 99}


def click(api, *tokens: str) -> dict:
    now = utcnow().isoformat() + "Z"
    events = [
        {
            "event_id": str(uuid4()),
            "event_type": "ad.clicked",
            "occurred_at": now,
            "payload": {"impression_token": token},
        }
        for token in tokens
    ]
    body = {"session_id": str(uuid4()), "sent_at": now, "device": "mobile", "events": events}
    response = api.post("/api/events", json=body)
    assert response.status_code == 202, response.text
    return response.json()


def serve(api) -> str:
    [slot] = ads(api)
    return slot["impression_token"]


def spent(engine) -> int:
    return sum(row.spend for row in rows(engine, AdDailyDelivery))


@pytest.fixture
def clock(monkeypatch):
    """서버 시각을 옮긴다. 30초 규칙을 기다리지 않고 확인한다."""
    now = [utcnow()]
    monkeypatch.setattr(serving, "utcnow", lambda: now[0])

    def later(seconds: int) -> None:
        now[0] += timedelta(seconds=seconds)

    return later


def test_click_is_charged_once(auth_client, make_ad, engine, clock):  # noqa: F811
    make_ad(**CPC)
    first = serve(auth_client)
    assert spent(engine) == 0  # 내보낸 것만으로는 비용이 없다
    click(auth_client, first)
    assert spent(engine) == 100
    clock(60)
    click(auth_client, first, first)  # 같은 노출을 다시 누름
    assert spent(engine) == 100

    second = serve(auth_client)
    click(auth_client, second)  # 다른 노출이지만 마지막으로 누른 지 30초가 안 됨
    assert spent(engine) == 100
    clock(30)
    click(auth_client, serve(auth_client))
    assert spent(engine) == 200
    assert sorted(row.charged for row in rows(engine, AdClick)) == [0, 100, 100]


def test_ad_stops_when_budget_is_used_up(auth_client, new_client, make_ad, engine):  # noqa: F811
    make_ad(**CPC | {"bid_amount": 200, "daily_budget": 500, "total_budget": 5000})
    # 하루 예산은 시간마다 나눠 풀린다. 시각과 관계없이 확인하려고 토큰을 먼저 받아 둔다.
    people = [auth_client, *(signed_up(new_client(), f"reader{n}") for n in range(3))]
    tokens = [serve(api) for api in people]
    for api, token in zip(people, tokens, strict=True):
        click(api, token)
    # 200 + 200 + 남은 100. 예산이 찬 뒤의 클릭은 비용이 없다.
    assert [row.charged for row in rows(engine, AdClick)].count(200) == 2
    assert spent(engine) == 500
    assert ads(auth_client) == []


def test_total_budget_is_kept(auth_client, make_ad, engine):  # noqa: F811
    make_ad(**CPC | {"total_budget": 130})
    token = serve(auth_client)
    with Session(engine) as db:
        yesterday = (utcnow() + serving.KST).date() - timedelta(days=1)
        db.add(AdDailyDelivery(campaign_id=1, delivery_date=yesterday, hour=1, served=1, spend=90))
        db.commit()
    click(auth_client, token)
    assert spent(engine) == 130


def test_impression_priced_campaign_is_not_charged_for_clicks(auth_client, make_ad, engine):  # noqa: F811
    make_ad(bid_type="cpm", bid_amount=1000)
    token = serve(auth_client)
    before = spent(engine)
    click(auth_client, token)
    assert spent(engine) == before and rows(engine, AdClick) == []


def test_forged_or_others_click_is_free(auth_client, other_client, make_ad, engine):  # noqa: F811
    make_ad(**CPC)
    token = serve(auth_client)
    assert click(other_client, token) == {"accepted": 0, "rejected": 1}
    assert click(auth_client, token[:-2] + "xx") == {"accepted": 0, "rejected": 1}
    assert spent(engine) == 0


def test_guest_click_is_charged_once(client, make_ad, engine):  # noqa: F811
    make_ad(**CPC)
    token = serve(client)
    click(client, token, token)
    assert spent(engine) == 100


def test_events_are_collected_when_charging_fails(auth_client, make_ad, engine, monkeypatch):  # noqa: F811
    make_ad(**CPC)
    token = serve(auth_client)

    def broken(*args):
        raise OperationalError("UPDATE", {}, Exception("잠금 실패"))

    monkeypatch.setattr(serving, "_upsert", broken)
    assert click(auth_client, token) == {"accepted": 1, "rejected": 0}
    # 기록도 함께 되돌려, 화면이 다시 보내면 그때 뺀다.
    assert spent(engine) == 0 and rows(engine, AdClick) == []


def test_other_events_do_not_touch_the_database(auth_client, make_ad, engine):  # noqa: F811
    make_ad(**CPC)
    counted: list[str] = []
    event.listen(engine, "before_cursor_execute", lambda *a: counted.append(a[2]))
    now = utcnow().isoformat() + "Z"
    viewed = {
        "event_id": str(uuid4()),
        "event_type": "post.viewed",
        "occurred_at": now,
        "payload": {"impression_id": str(uuid4()), "post_id": 1},
    }
    body = {"session_id": str(uuid4()), "sent_at": now, "device": "mobile", "events": [viewed]}
    assert auth_client.post("/api/events", json=body).json()["accepted"] == 1
    assert not any("ad_" in query for query in counted)


def test_ended_campaign_still_counts_late_click(auth_client, make_ad, engine):  # noqa: F811
    """광고를 받은 뒤 캠페인이 끝나도 눌렀으면 비용이다."""
    make_ad(**CPC)
    token = serve(auth_client)
    with Session(engine) as db:
        db.execute(update(AdCampaign).values(status="ended"))
        db.commit()
        assert db.scalar(select(AdCampaign.status)) == "ended"
    click(auth_client, token)
    assert spent(engine) == 100


def test_rule_is_same_as_report():
    assert ad_performance.REPEAT_CLICK == serving.REPEAT_CLICK
