"""관리자 관심도 조회 (#258). 숫자는 집계 표에서 직접 센 값과 비교한다."""

import re
from datetime import datetime
from pathlib import Path

import pytest
from sqlalchemy import event, select, text
from sqlalchemy.orm import Session

from tests.helpers import set_user
from tmi_admin.modules.accounts.models import User
from tmi_admin.modules.analytics import interest
from tmi_admin.modules.posts.models import Post

URL = "/api/admin/content/interest"
# 한국 시간 12월 21일 0시부터 22일 24시까지
PARAMS = {"from": "2026-12-20T15:00:00Z", "to": "2026-12-22T15:00:00Z", "granularity": "day"}
SQL = Path(__file__).resolve().parents[4] / "database/migrations/017_post_dwell_daily.sql"
COLUMNS = re.findall(r"^    `(\w+)`", SQL.read_text(encoding="utf-8"), re.M)


@pytest.fixture
def store(staff_client, engine, tmp_path, monkeypatch):
    """SQLite에 분석 DB를 붙인다. 표의 열은 실제 SQL에서 가져온다."""

    def attach(connection, _record) -> None:
        connection.execute(f"ATTACH '{engine.url.database}' AS tmi")
        connection.execute(f"ATTACH '{tmp_path / 'analytics.db'}' AS tmi_analytics")

    set_user(engine, "tester1", role="analyst")
    event.listen(engine, "connect", attach)
    engine.dispose()
    with engine.begin() as db:
        db.execute(text(f"CREATE TABLE tmi_analytics.post_dwell_daily ({', '.join(COLUMNS)})"))
    monkeypatch.setattr(
        interest,
        "analytics",
        lambda db, sql, **params: [dict(r) for r in db.execute(text(sql), params).mappings()],
    )
    return engine


@pytest.fixture
def add(store):
    """글을 만들고 하루 집계를 넣는다. days는 (날짜, 노출, 건너뜀, 5초 이상, 체류 ms)."""

    def make(title, *days, kind="text", plays=0, completed=0, likes=(), status="active") -> int:
        with Session(store) as db:
            author = db.scalar(select(User.id))
            post = Post(author_id=author, title=title, content="내용", status=status)
            db.add(post)
            db.commit()
            post_id = post.id
        with store.begin() as db:
            for n, at in enumerate(likes):
                db.execute(
                    text("INSERT INTO post_likes (post_id,user_id,created_at) VALUES (:p,:u,:at)"),
                    {"p": post_id, "u": 1000 + n, "at": at},
                )
            for day, seen, skipped, interested, ms in days:
                row = dict.fromkeys(COLUMNS, 0) | {
                    "stat_date": day,
                    "post_id": post_id,
                    "content_type": kind,
                    "exposures": seen,
                    "grade_skip": skipped,
                    "grade_interest": interested,
                    "grade_view": seen - skipped - interested,
                    "dwell_p50_ms": ms,
                    "video_plays": plays,
                    "video_completed": completed,
                }
                names = ",".join(row)
                values = ",".join(f":{name}" for name in row)
                db.execute(
                    text(f"INSERT INTO tmi_analytics.post_dwell_daily ({names}) VALUES ({values})"),
                    row,
                )
        return post_id

    return make


def test_only_analysts_can_read(staff_client, engine):
    assert staff_client.get(URL, params=PARAMS).status_code == 403
    set_user(engine, "tester1", role="operator")
    assert staff_client.get(URL, params=PARAMS).status_code == 403
    set_user(engine, "tester1", role="admin")
    assert staff_client.get(URL, params={**PARAMS, "to": PARAMS["from"]}).status_code == 422
    assert staff_client.get(URL, params=PARAMS).json() == {
        "from": "2026-12-21",
        "to": "2026-12-22",
        "types": [],
        "posts": {"high": [], "quiet": [], "skipped": []},
    }


def test_numbers_match_the_daily_table(staff_client, add):
    inside = datetime(2026, 12, 21, 3)
    post_id = add(
        "이틀 동안 본 글",
        ("2026-12-20", 900, 900, 0, 100),  # 조회 기간 밖
        ("2026-12-21", 60, 6, 30, 2000),
        ("2026-12-22", 140, 14, 100, 6000),
        likes=[inside, datetime(2026, 12, 20, 14, 59), datetime(2026, 12, 22, 15)],
    )
    add("영상", ("2026-12-22", 80, 20, 40, 5000), kind="video", plays=60, completed=15)
    data = staff_client.get(URL, params=PARAMS).json()
    assert data["types"] == [
        {
            "content_type": "text",
            "exposures": 200,
            "dwell_ms": 6000,  # 200번 중 140번이 있는 날의 값
            "interest_rate": 65.0,
            "skip_rate": 10.0,
            "completion_rate": None,
        },
        {
            "content_type": "video",
            "exposures": 80,
            "dwell_ms": 5000,
            "interest_rate": 50.0,
            "skip_rate": 25.0,
            "completion_rate": 25.0,
        },
    ]
    assert data["posts"]["high"][0] == {
        "id": post_id,
        "title": "이틀 동안 본 글",
        "content_type": "text",
        "exposures": 200,
        "interest_rate": 65.0,
        "skip_rate": 10.0,
        "likes": 1,
        "dwell_ms": 6000,
    }


def test_partial_days_are_included(staff_client, add):
    add("글", ("2026-12-21", 60, 0, 30, 5000))
    period = {**PARAMS, "from": "2026-12-21T07:00:00Z", "to": "2026-12-22T07:00:00Z"}
    data = staff_client.get(URL, params=period).json()
    assert (data["from"], data["to"]) == ("2026-12-21", "2026-12-22")
    assert data["types"][0]["exposures"] == 60


def test_few_exposures_have_no_rates(staff_client, add):
    add("조금 본 글", ("2026-12-21", 49, 0, 49, None), plays=49, completed=49, kind="video")
    data = staff_client.get(URL, params=PARAMS).json()
    [row] = data["types"]
    assert row["exposures"] == 49
    for name in ("dwell_ms", "interest_rate", "skip_rate", "completion_rate"):
        assert row[name] is None
    assert data["posts"] == {"high": [], "quiet": [], "skipped": []}


def test_lists(staff_client, add):
    day = "2026-12-21"
    liked = [datetime(2026, 12, 21, 3)] * 5
    popular = add("인기", (day, 100, 0, 90, 9000), likes=liked)
    quiet = add("조용", (day, 100, 0, 80, 8000))
    middle = add("보통", (day, 100, 20, 50, 5000), likes=liked[:2])
    skipped = add("지나침", (day, 100, 70, 10, 300), likes=liked[:1])
    unseen = add("관심 없음", (day, 100, 90, 0, 200), likes=liked)
    add("숨긴 글", (day, 100, 0, 100, 9000), status="hidden")
    add("삭제한 글", (day, 100, 0, 100, 9000), status="deleted")
    lists = staff_client.get(URL, params=PARAMS).json()["posts"]
    found = {name: [row["id"] for row in rows] for name, rows in lists.items()}
    assert found == {
        "high": [popular, quiet, middle, skipped],
        "quiet": [quiet],
        "skipped": [unseen, skipped, middle],
    }


def test_lists_stop_at_ten():
    row = {"title": "글", "content_type": "text", "exposures": 100, "skipped": 1, "likes": 0}
    lists = interest.pick([{**row, "id": n, "interested": n} for n in range(1, 21)])
    assert [x["id"] for x in lists["high"]] == list(range(20, 10, -1))
    assert [x["id"] for x in lists["skipped"]] == list(range(1, 11))
