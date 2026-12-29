"""유형별 게시글과 반응 (transforms/content_hourly.py). Spark 없이 시간 계산과 저장만 본다."""

import re
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import create_engine, event, text

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "data-pipelines/transforms"))
import content_hourly as content  # noqa: E402

NOW = datetime(2026, 12, 28, 3, 10)
HOUR = datetime(2026, 12, 28, 2)
INSTALL = (ROOT / "database/schema/install.sql").read_text(encoding="utf-8")


def columns() -> list[str]:
    body = INSTALL[INSTALL.index("CREATE TABLE `content_hourly`") :]
    return re.findall(r"^    `(\w+)`", body[: body.index("PRIMARY KEY")], re.M)


@pytest.fixture
def db(tmp_path):
    engine = create_engine("sqlite://")

    @event.listens_for(engine, "connect")
    def attach(connection, _record):
        for name in ("tmi", "tmi_admin"):
            connection.execute(f"ATTACH DATABASE '{(tmp_path / name).as_posix()}.db' AS {name}")

    with engine.begin() as connection:
        connection.execute(text("CREATE TABLE tmi.media_assets (post_id INTEGER, kind)"))
        connection.execute(
            text(
                f"CREATE TABLE tmi_admin.content_hourly ({', '.join(columns())}, "
                "PRIMARY KEY (bucket_start, content_type))"
            )
        )
    yield engine
    engine.dispose()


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
    assert list(content.COLUMNS) == columns()


def test_only_finished_hours_are_counted():
    ended = datetime(2026, 12, 28, 3)
    assert content.hours(None, NOW) == (ended - timedelta(days=1), ended)
    # 한국 시간 28일은 아직 진행 중이고 27일은 끝났다.
    assert content.hours(date(2026, 12, 28), NOW) == (datetime(2026, 12, 27, 15), ended)
    assert content.hours(date(2026, 12, 27), NOW)[1] == datetime(2026, 12, 27, 15)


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
