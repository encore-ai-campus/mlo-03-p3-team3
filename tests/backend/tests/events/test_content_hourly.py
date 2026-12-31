"""유형별 게시글과 반응 (transforms/content_hourly.py). Spark 없이 시간 계산과 저장만 본다."""

from datetime import date, datetime, timedelta

import content_hourly as content
import pytest
from sqlalchemy import text

from tests.batch import columns, make

NOW = datetime(2026, 12, 28, 3, 10)
HOUR = datetime(2026, 12, 28, 2)


@pytest.fixture
def db(split_db):
    engine = split_db("tmi", "tmi_admin")
    with engine.begin() as connection:
        make(connection, "tmi.media_assets", "post_id INTEGER, kind")
        make(connection, "tmi_admin.content_hourly", key="bucket_start, content_type")
        make(connection, "tmi_admin.pipeline_runs", "job, status, is_backfill, started_at")
    return engine


def counted(hour: datetime, kind: str, posts: int) -> dict:
    zero = dict.fromkeys(content.COUNTS.values(), 0)
    return zero | {"bucket_start": hour, "content_type": kind, "posts_created": posts}


def saved(engine) -> dict[tuple[str, str], int]:
    with engine.connect() as connection:
        found = connection.execute(text("SELECT * FROM tmi_admin.content_hourly")).mappings()
        return {
            (row["bucket_start"][8:13], row["content_type"]): row["posts_created"] for row in found
        }


def test_every_column_of_the_installed_table_is_filled():
    assert list(content.COLUMNS) == columns("content_hourly")


def test_only_finished_hours_are_counted():
    ended = datetime(2026, 12, 28, 3)
    assert content.hours(None, NOW) == (ended - timedelta(days=1), ended)
    # 한국 시간 28일은 아직 진행 중이고 27일은 끝났다.
    assert content.hours(date(2026, 12, 28), NOW) == (datetime(2026, 12, 27, 15), ended)
    assert content.hours(date(2026, 12, 27), NOW)[1] == datetime(2026, 12, 27, 15)


@pytest.mark.parametrize(
    "runs, expected",
    [
        ([], NOW - timedelta(days=1)),
        ([("success", 0, NOW - timedelta(hours=1))], NOW - timedelta(minutes=70)),
        # 실패와 손으로 다시 계산한 것은 지난번으로 치지 않는다.
        (
            [
                ("success", 0, NOW - timedelta(hours=3)),
                ("failed", 0, NOW - timedelta(hours=1)),
                ("success", 1, NOW - timedelta(hours=1)),
            ],
            NOW - timedelta(minutes=190),
        ),
        ([("success", 0, NOW - timedelta(days=3))], NOW - timedelta(days=1)),
    ],
)
def test_only_what_arrived_after_the_last_success_is_read(db, runs, expected):
    with db.begin() as connection:
        for status, again, at in runs:
            connection.execute(
                text("INSERT INTO tmi_admin.pipeline_runs VALUES (:job, :status, :again, :at)"),
                {"job": content.JOB, "status": status, "again": again, "at": str(at)},
            )
    assert content.since(db, NOW) == expected


def test_a_video_wins_over_images_and_posts_without_files_are_left_out(db):
    with db.begin() as connection:
        connection.execute(
            text("INSERT INTO tmi.media_assets VALUES (:post, :kind)"),
            [
                {"post": post, "kind": kind}
                for post, kind in ((1, "image"), (2, "video"), (2, "image"), (9, "image"))
            ]
            + [{"post": 1500, "kind": "video"}],
        )
    assert content.types_of(db, range(1, 1501)) == {
        1: "image",
        2: "video",
        9: "image",
        1500: "video",
    }


def test_the_counted_hours_are_replaced_and_others_stay(db):
    before = HOUR - timedelta(hours=1)
    content.save(db, before, NOW, [counted(before, "text", 1), counted(HOUR, "video", 2)])
    # 다시 세니 동영상 글이 text였다. 옛 행이 남으면 두 번 세어진다.
    assert content.save(db, HOUR, NOW, [counted(HOUR, "text", 2)]) == 1
    assert saved(db) == {("28 01", "text"): 1, ("28 02", "text"): 2}
