"""같은 조회 기간이면 막대 단위를 바꿔도 합계가 같다."""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy.orm import Session

from tests.helpers import set_user
from tmi_sns.db.base import utcnow
from tmi_sns.modules.accounts.models import User

URL = "/api/admin/members"


def window(hours, unit, end=None):
    end = end or datetime.now(UTC)
    start = end - timedelta(hours=hours)
    return {"from": start.isoformat(), "to": end.isoformat(), "granularity": unit}


@pytest.mark.parametrize("hours,units", [(1, ["minute", "hour"]), (24, ["minute", "hour"])])
def test_total_does_not_depend_on_unit(staff_client, staff_other, engine, hours, units):
    set_user(engine, "tester1", role="analyst")
    with Session(engine) as db:
        for user, ago in zip(db.query(User).order_by(User.id), (7, 41), strict=False):
            user.created_at = utcnow() - timedelta(minutes=ago)
        db.commit()
    end = datetime.now(UTC)
    for unit in units:
        data = staff_client.get(URL, params=window(hours, unit, end)).json()
        assert sum(row["value"] for row in data["series"]) == data["joined"]["value"] == 2


def test_minute_labels_and_open_bucket(staff_client, engine):
    set_user(engine, "tester1", role="analyst")
    rows = staff_client.get(URL, params=window(1, "minute")).json()["series"]
    assert len(rows) in (60, 61)
    assert not any(row["provisional"] for row in rows[:-1])
    past = window(1, "minute", datetime.now(UTC) - timedelta(days=3))
    assert not any(
        row["provisional"] for row in staff_client.get(URL, params=past).json()["series"]
    )


def test_minutes_are_limited_to_a_day(staff_client, engine):
    set_user(engine, "tester1", role="analyst")
    assert staff_client.get(URL, params=window(25, "minute")).status_code == 422
    assert staff_client.get(URL, params=window(1, "7m")).status_code == 422


def test_dashboard_has_three_activities(staff_client, engine):
    set_user(engine, "tester1", role="analyst")
    data = staff_client.get("/api/admin/dashboard", params=window(1, "minute")).json()
    assert len(data["series"]) == len(data["responses"]) == len(data["signups"]) >= 60
