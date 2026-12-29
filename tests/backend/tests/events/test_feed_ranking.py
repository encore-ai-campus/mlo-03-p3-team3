"""추천 피드의 학습 자료(transforms/feed_ranking.py). 노출보다 나중의 값이 섞이지 않아야 한다.

pyspark 3.5.8과 Java 17이 없으면 건너뛴다.
"""

import json
import sys
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "data-pipelines/transforms"))
import feed_ranking as job  # noqa: E402
import lake  # noqa: E402
import lake_daily  # noqa: E402
from ad_mart import session  # noqa: E402

FIRST = date(2027, 1, 1)
DAYS = [FIRST + timedelta(days=n) for n in range(4)]
VERSION = date(2027, 1, 6)
FACT_SCHEMA = (
    "impression_id STRING, user_id BIGINT, post_id BIGINT, author_id BIGINT, is_virtual BOOLEAN, "
    "exposed_at TIMESTAMP, surface STRING, feed_position INT, candidate_source STRING, "
    "is_interested BOOLEAN, is_liked BOOLEAN, is_bookmarked BOOLEAN, is_commented BOOLEAN, "
    "is_author_followed BOOLEAN, is_not_interested BOOLEAN"
)


@pytest.fixture(scope="module")
def spark():
    pytest.importorskip("pyspark")
    made = session("test-feed-ranking")
    made.sparkContext.setLogLevel("ERROR")
    yield made
    made.stop()


@pytest.fixture
def store(spark, tmp_path, monkeypatch) -> lake.Lake:
    def save(_engine, _day, observed):
        return [name for name, value in observed.items() if not lake_daily.passed(name, value)]

    monkeypatch.setattr(job, "save_checks", save)
    monkeypatch.setattr(job, "settled", lambda store, day: store.has(job.FACT, day))
    return lake.Lake(spark, (tmp_path / "lake").as_uri())


def kst(day: date, hour: int, minute: int = 0) -> datetime:
    return datetime(day.year, day.month, day.day, hour, minute, tzinfo=UTC) - timedelta(hours=9)


def shown(name: str, at: datetime, **changes) -> tuple:
    row = {
        "impression_id": name,
        "user_id": 1,
        "post_id": 10,
        "author_id": 7,
        "is_virtual": False,
        "exposed_at": at,
        "surface": "home_recommended",
        "feed_position": 3,
        "candidate_source": "popular",
        "is_interested": False,
        "is_liked": False,
        "is_bookmarked": False,
        "is_commented": False,
        "is_author_followed": False,
        "is_not_interested": None,
    } | changes
    return tuple(row.values())


def fill(spark, store, facts: dict[date, list[tuple]], tags=((10, 5, "여행"),)) -> None:
    def save(rows, schema, table, day):
        store.write(spark.createDataFrame(list(rows), schema), table, day)

    for day, rows in facts.items():
        save(rows, FACT_SCHEMA, job.FACT, day)
    for day in lake_daily.days_between(FIRST - timedelta(days=2), DAYS[-1]):
        n = (day - FIRST).days + 2  # 날마다 값이 달라 어느 날의 것을 썼는지 안다.
        taken = kst(day + timedelta(days=1), 5, 50)
        save(
            [(10, 7, n * 100, n, 2, 20, kst(date(2026, 12, 31), 0), taken)],
            "post_id BIGINT, author_id BIGINT, like_count INT, comment_count INT, "
            "title_length INT, content_length INT, post_created_at TIMESTAMP, "
            "captured_at TIMESTAMP",
            job.POSTS,
            day,
        )
        save(tags, "post_id BIGINT, hashtag_id BIGINT, tag_name STRING", job.HASHTAGS, day)
        media = [(10, "image", "attached"), (10, "video", "attached")]
        save(media, "post_id BIGINT, media_kind STRING, media_status STRING", job.MEDIA, day)
        save(
            [(1, "tag", 5, n * 10, n), (1, "author", 7, n * 20, n * 2)],
            "user_id BIGINT, interest_type STRING, interest_id BIGINT, impression_count BIGINT, "
            "interested_count BIGINT",
            job.INTEREST,
            day,
        )


def daily(extra: list[tuple] = ()) -> dict[date, list[tuple]]:
    facts = {day: [shown(f"noon-{day}", kst(day, 12))] for day in DAYS}
    facts[DAYS[1]] += extra
    return facts


def make(spark, store, days=DAYS) -> tuple[dict, dict]:
    card = job.make(spark, store, None, days, VERSION)
    folder = f"{store.root}/ai/feed_ranking/v={VERSION}"
    return card, {row.sample_id: row for row in spark.read.parquet(folder).collect()}


def test_only_values_known_before_the_exposure_are_used(spark, store):
    day = DAYS[1]
    dawn = [
        shown("before-copy", kst(day, 3)),  # 그날 5시 50분의 사본은 아직 없다.
        shown("after-copy", kst(day, 6)),
        shown("midnight", kst(day, 0, 10)),  # 전날의 반응을 아직 기다리는 중이다.
    ]
    fill(spark, store, daily(dawn))
    _, rows = make(spark, store)

    # dt가 day-1인 사본의 n은 2, 그 전날은 1이다.
    likes = {name: rows[name].f_like_count for name in ("before-copy", "after-copy", "midnight")}
    assert likes == {"before-copy": 100, "after-copy": 200, "midnight": 100}
    seen = {name: rows[name].f_tag_impression_count for name in likes}
    assert seen == {"before-copy": 20, "after-copy": 20, "midnight": 10}
    assert rows["after-copy"].f_author_interested_count == 4
    assert rows["after-copy"].f_post_age_hours == 54
    assert rows["after-copy"].f_content_type == "video"


def test_label_puts_not_interested_first(spark, store):
    at = kst(DAYS[1], 13)
    fill(
        spark,
        store,
        daily(
            [
                shown("no", at, is_not_interested=True, is_liked=True, is_interested=True),
                shown("liked", at, is_liked=True, is_not_interested=False),
                shown("long", at, is_interested=True),
                shown("passed", at),
            ]
        ),
    )
    _, rows = make(spark, store)
    labels = {name: rows[name].label for name in ("no", "liked", "long", "passed")}
    assert labels == {"no": 0, "liked": 1, "long": 1, "passed": 0}


def test_dropped_rows_are_counted_by_reason(spark, store):
    at = kst(DAYS[1], 13)
    fill(
        spark,
        store,
        daily(
            [
                shown("guest", at, user_id=None),
                shown("detail", at, surface="post_detail"),
                shown("unknown", at, candidate_source=None),
                shown("new", at, post_id=11),
                shown("test", at, post_id=12),
                shown("virtual", at, is_virtual=True, user_id=2, is_liked=True),
            ]
        ),
        tags=((10, 5, "여행"), (12, 6, job.TEST_TAG)),
    )
    card, rows = make(spark, store)

    assert card["excluded"] == {
        "guest": 1,
        "other_surface": 1,
        "unknown_source": 1,
        "no_copy_before": 1,
        "test_post": 1,
    }
    assert card["rows"] == len(rows) == 5
    assert card["members"]["virtual"] == {
        "rows": 1,
        "positives": 1,
        "positive_rate": 1.0,
        "members": 1,
    }
    assert rows["virtual"].f_tag_impression_count == 0  # 처음 온 회원


def test_days_are_split_in_order_and_results_are_not_features(spark, store):
    fill(spark, store, daily())
    card, rows = make(spark, store)

    assert {name: part["days"] for name, part in card["splits"].items()} == {
        "train": [str(DAYS[0]), str(DAYS[1])],
        "valid": [str(DAYS[2])],
        "test": [str(DAYS[3])],
    }
    names = set(rows[f"noon-{FIRST}"].asDict())
    assert not any(name.startswith("is_") for name in names - {"is_virtual"})
    assert not any("_ms" in name or name == "captured_at" for name in names)
    path = Path(f"{store.root}/ai/feed_ranking/v={VERSION}/_card.json".removeprefix("file:"))
    assert json.loads(path.read_text(encoding="utf-8")) == card


def test_too_few_days_or_a_finished_version_makes_nothing(spark, store):
    facts = daily()
    facts[DAYS[0]] = [shown("old", kst(DAYS[0], 12), candidate_source=None)]
    fill(spark, store, facts)
    with pytest.raises(SystemExit, match="2일"):
        make(spark, store, DAYS[:3])
    make(spark, store)
    with pytest.raises(SystemExit, match="이미"):
        make(spark, store)
