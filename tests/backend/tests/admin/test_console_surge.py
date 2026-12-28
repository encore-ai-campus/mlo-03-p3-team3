"""관리자 급증 목록 (#261). 표의 열은 실제 SQL에서 가져온다."""

import re
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import event, select, text
from sqlalchemy.orm import Session

from tests.helpers import set_user
from tmi_admin.modules.accounts.models import User
from tmi_admin.modules.analytics import surge
from tmi_admin.modules.posts.models import Post

URL = "/api/admin/content/surge"
NOW = datetime(2026, 12, 24, 12, 0, 30)
SQL = Path(__file__).resolve().parents[4] / "database/migrations/020_post_surge_5m.sql"
TABLE = SQL.read_text(encoding="utf-8").split("PRIMARY KEY")[0]
COLUMNS = re.findall(r"^    `(\w+)`", TABLE, re.M)


def read(db, sql, **params):
    """SQLite는 시각을 글자로 돌려준다. MariaDB처럼 datetime으로 바꾼다."""
    times = ("latest", "window_end")
    return [
        {k: datetime.fromisoformat(v) if k in times and v else v for k, v in row.items()}
        for row in db.execute(text(sql), {k: at(v) for k, v in params.items()}).mappings()
    ]


def at(value):
    return value.isoformat(" ") if isinstance(value, datetime) else value


@pytest.fixture
def add(staff_client, engine, tmp_path, monkeypatch):
    def attach(connection, _record) -> None:
        connection.execute(f"ATTACH '{engine.url.database}' AS tmi")
        connection.execute(f"ATTACH '{tmp_path / 'analytics.db'}' AS tmi_analytics")

    set_user(engine, "tester1", role="analyst")
    event.listen(engine, "connect", attach)
    engine.dispose()
    with engine.begin() as db:
        db.execute(text(f"CREATE TABLE tmi_analytics.post_surge_5m ({', '.join(COLUMNS)})"))
    monkeypatch.setattr(surge, "analytics", read)
    monkeypatch.setattr(surge, "utcnow", lambda: NOW)

    def make(title, *windows, status="active") -> int:
        """windows는 (몇 분 전에 끝난 구간, 관심 회원, 평소, 급증)."""
        with Session(engine) as db:
            post = Post(
                author_id=db.scalar(select(User.id)), title=title, content="내용", status=status
            )
            db.add(post)
            db.commit()
            post_id = post.id
        with engine.begin() as db:
            for minutes, interested, usual, is_surge in windows:
                end = NOW.replace(second=0) - timedelta(minutes=minutes)
                row = dict.fromkeys(COLUMNS, 0) | {
                    "window_end": at(end),
                    "post_id": post_id,
                    "viewers": 40,
                    "interested": interested,
                    "usual": usual,
                    "is_surge": is_surge,
                }
                db.execute(
                    text(
                        f"INSERT INTO tmi_analytics.post_surge_5m ({','.join(row)}) "
                        f"VALUES ({','.join(':' + name for name in row)})"
                    ),
                    row,
                )
        return post_id

    return make


def test_only_analysts_can_read(staff_client, engine):
    for role in ("member", "operator"):
        set_user(engine, "tester1", role=role)
        assert staff_client.get(URL).status_code == 403
    set_user(engine, "tester1", role="admin")
    assert staff_client.get(URL).json() == {"state": "missing", "latest": None, "posts": []}


def test_each_post_shows_its_last_surge(staff_client, add):
    post_id = add("두 번 급증", (0, 9, 8, 0), (3, 30, 4, 1), (20, 50, 4, 1))
    assert staff_client.get(URL).json() == {
        "state": "ready",
        "latest": "2026-12-24T12:00:00Z",
        "posts": [
            {
                "id": post_id,
                "title": "두 번 급증",
                "window_end": "2026-12-24T11:57:00Z",
                "viewers": 40,
                "interested": 30,
                "usual": 4.0,
            }
        ],
    }


def test_recent_and_strong_surges_come_first(staff_client, add):
    older = add("조금 전", (10, 90, 2, 1))
    weak = add("지금 약하게", (1, 12, 4, 1))
    strong = add("지금 세게", (1, 40, 4, 1))
    add("지난 급증", (60, 90, 2, 1))
    add("급증 아님", (1, 90, 80, 0))
    add("숨긴 글", (1, 90, 2, 1), status="hidden")
    posts = staff_client.get(URL).json()["posts"]
    assert [row["id"] for row in posts] == [strong, weak, older]


@pytest.mark.parametrize(("minutes", "state"), [(29, "ready"), (30, "quiet")])
def test_old_results_are_marked(staff_client, add, minutes, state):
    add("글", (minutes, 5, 2, 0))
    assert staff_client.get(URL).json()["state"] == state


def test_list_stops_at_ten(staff_client, add):
    for n in range(12):
        add(f"글 {n}", (1, 20 + n, 1, 1))
    posts = staff_client.get(URL).json()["posts"]
    assert [row["interested"] for row in posts] == list(range(31, 21, -1))
