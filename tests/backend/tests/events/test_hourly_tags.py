"""같은 한국 날짜의 태그를 시간별로 집계한다. 게시물 원문은 쓰지 않는다."""

import json
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[4] / "data-pipelines/transforms"))
import hourly_tags as tags  # noqa: E402

START = datetime(2026, 12, 28, 15)  # 한국 시간 자정


def test_latest_visibility_and_thresholds():
    pytest.importorskip("pyspark")
    from ad_mart import session

    spark = session("hourly-tags-synthetic")
    spark.sparkContext.setLogLevel("ERROR")
    try:

        def post(n, hour=0, *, version=1, who=None, state="active", terms=("영상", "영상")):
            created = (START + timedelta(hours=hour)).replace(tzinfo=UTC)
            data = {
                "post_id": n,
                "author_id": who or n,
                "status": state,
                "version": version,
                "tags": terms,
                "created_at": created.isoformat(),
            }
            return (tags.POSTS, json.dumps({"payload": data}))

        rows = [post(i) for i in range(1, 6)]
        rows += [post(1), post(6, version=2, state="deleted"), post(6)]
        rows += [post(7), post(7, version=2, state="hidden"), post(8, who=1)]
        rows += [post(i, 1) for i in range(20, 24)]
        rows += [post(i, 2) for i in range(30, 35)]
        rows += [post(i, 0, terms=("test@local",)) for i in range(50, 55)]

        def aggregate(sample):
            frame = spark.createDataFrame(sample, "topic string, value string")
            assert tags.observed(frame, START, START + 2 * tags.HOUR) == [START, START + tags.HOUR]
            return sorted(tags.count(frame, START, START + 2 * tags.HOUR))

        assert aggregate(rows) == [(START, "영상", 6, 5)]
        assert aggregate(rows + [post(24, 1)]) == [
            (START, "영상", 6, 5),
            (START + tags.HOUR, "영상", 5, 5),
        ]
    finally:
        spark.stop()


def test_publish_and_repair():
    from sqlalchemy import create_engine, text
    from sqlalchemy.exc import IntegrityError

    engine = create_engine("sqlite://")
    with engine.begin() as db:
        db.execute(text("ATTACH ':memory:' AS tmi"))
        db.execute(text("ATTACH ':memory:' AS tmi_admin"))
        db.execute(
            text("""CREATE TABLE tmi_admin.content_tag_hourly
        (bucket_start,tag_id,posts,unique_authors,computed_at,is_provisional,
        PRIMARY KEY(bucket_start,tag_id))""")
        )
        db.execute(text("CREATE TABLE tmi.hashtags(id,name,review_status)"))
        db.execute(
            text("INSERT INTO tmi.hashtags VALUES(8,'영상','approved'),(9,'검색','pending')")
        )
    hours = [START, START + tags.HOUR]
    now = START + 2 * tags.HOUR
    for n in [5, 5, 7]:
        totals = [(START, "영상", n, 5), (START, "검색", 10, 8)]
        assert tags.publish(engine, hours, totals, now) == 1
    assert tags.publish(engine, hours, [], now - tags.HOUR) == 0
    with pytest.raises(SystemExit):
        tags.publish(engine, [], [], now)
    with pytest.raises(IntegrityError):
        tags.publish(engine, hours, totals * 2, now)
    with engine.begin() as db:
        rows = db.execute(
            text(
                "SELECT tag_id,posts,unique_authors FROM tmi_admin.content_tag_hourly "
                "ORDER BY tag_id"
            )
        ).all()
        assert rows == [(0, 0, 0), (0, 0, 0), (8, 7, 5)]
    from sqlalchemy import select
    from sqlalchemy.orm import Session

    from tmi_admin.modules.trends.models import ContentTagHourly as Tag

    with Session(engine) as session:
        assert (
            session.scalar(select(Tag.posts).where(Tag.tag_id == 8, Tag.bucket_start == START)) == 7
        )
    assert tags.publish(engine, hours, [], now) == 0
    with engine.begin() as db:
        assert db.scalar(text("SELECT COUNT(*) FROM tmi_admin.content_tag_hourly")) == 2
