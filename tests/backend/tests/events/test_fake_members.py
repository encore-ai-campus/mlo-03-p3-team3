"""통계에서 빼는 기록 (transforms/daily.py의 fake). Spark와 SQLite가 같게 읽는 조건이다."""

import sqlite3
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "data-pipelines/transforms"))
from daily import fake  # noqa: E402


@pytest.mark.parametrize(
    ("session", "user", "dropped"),
    [
        ("feed0257-1", 26_606, False),  # 가입해서 쓰는 가상 회원
        ("feed0257-1", 9_000_000_001, True),  # 시험 도구가 지어낸 회원
        ("feed0257-1", None, True),
        ("a1b2", 11, False),
        ("a1b2", None, False),  # 로그인하지 않은 방문자
        (None, 11, False),  # 서버가 남긴 기록
        (None, None, False),
    ],
)
def test_only_members_that_do_not_exist_are_dropped(session, user, dropped):
    row = sqlite3.connect(":memory:").execute(
        f"SELECT {fake('s', 'u')} FROM (SELECT ? AS s, ? AS u)", (session, user)
    )
    assert bool(row.fetchone()[0]) is dropped
