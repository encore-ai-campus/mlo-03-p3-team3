"""Spark에서도 쓰는 집계 SQL을 외부 서비스 없이 검증한다."""

import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[4] / "data-pipelines/transforms"))
import member_retention as job  # noqa: E402


def test_segments():
    db = sqlite3.connect(":memory:")
    db.execute("""CREATE TABLE daily_counts AS
        SELECT 1 user_id, 40 days_since_joined, 7 active_day_count_7d, 28 active_day_count_28d,
               true complete
        UNION ALL SELECT 2,40,2,14,true
        UNION ALL SELECT 3,40,2,15,true
        UNION ALL SELECT 4,40,0,0,true
        UNION ALL SELECT 5,6,0,0,true
        UNION ALL SELECT 6,40,0,0,false""")
    result = {i: segment for i, segment, _ in db.execute(job.SEGMENTS)}
    assert result == {1: "heavy", 2: "regular", 3: "cooling", 4: "dormant", 5: "new", 6: "regular"}


def test_received():
    db = sqlite3.connect(":memory:")
    db.executescript("""
    CREATE TABLE authors AS SELECT 8 post_id, 1 author_id;
    CREATE TABLE reactions AS SELECT 8 post_id, true is_added,'like' reaction_type
    UNION ALL SELECT 8,false,'like' UNION ALL SELECT 8,true,'bookmark';
    CREATE TABLE comment_changes AS SELECT 8 post_id,'comment.created' event_type
    UNION ALL SELECT 8,'comment.deleted';
    CREATE TABLE relations AS SELECT 1 target_user_id,true is_added,'follow' relation_type
    UNION ALL SELECT 1,true,'block';
    """)
    assert db.execute(job.RECEIVED).fetchall() == [(1, 1, 1, 1)]


def test_churn():
    db = sqlite3.connect(":memory:")
    db.execute("""CREATE TABLE history(user_id,dt,is_virtual,status,is_active,
        active_day_count_28d,activity_change_ratio,days_since_joined,
        received_like_count,received_comment_count,received_follow_count,follow_count)""")
    for user in range(6):
        for day in range(1, 43):
            if user == 5 and day == 39:
                continue
            status = "active"
            if user == 3 and day == 34:
                status = "suspended"
            if user == 4 and day >= 30:
                status = "withdrawn"
            db.execute(
                "INSERT INTO history VALUES(?,?,?,?,?,?,?,?,1,1,1,1)",
                (
                    user,
                    day,
                    user == 2,
                    status,
                    day == 28 or (user == 1 and day == 42),
                    1,
                    None,
                    day,
                ),
            )
    rows = db.execute(job.TRAINING, {"cutoff": 28}).fetchall()
    assert sorted(rows) == [(i, 28, 1, None, 28, 28, 28, 28, 28, 1 - i) for i in (0, 1)]
