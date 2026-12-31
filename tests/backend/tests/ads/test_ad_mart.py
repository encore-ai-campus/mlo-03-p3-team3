"""광고 노출 표와 학습 자료 (transforms/ad_mart.py, ad_training.py).

실제로 표를 만드는 시험은 pyspark 3.5.8과 Java 17이 있을 때만 돈다. CI에는 없어 건너뛴다.
"""

import json
import random
import re
from collections import Counter
from datetime import date, datetime, timedelta
from pathlib import Path

import ad_mart as mart
import ad_performance as old
import ad_training as training
import db_daily
import lake
import lake_daily
import pytest
import today_search
from sqlalchemy import text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from tests.batch import columns, make
from tmi_admin.modules.ads.admin import mart as admin_mart
from tmi_advertiser.modules.ads import insights

ROOT = Path(__file__).resolve().parents[4]

DAY = date(2026, 12, 10)
SIM = "feed0257-0000-4000-8000-000000000001"
REAL = "4f1c2d3e-0000-4000-8000-000000000001"


def at(day: date, hour: float = 12) -> datetime:
    """한국 시간."""
    return lake_daily.bounds(day)[0] + timedelta(hours=hour)


@pytest.fixture
def db(split_db, monkeypatch):
    monkeypatch.setattr(mart, "require", lambda *_: None)  # 조건은 test_silver.py가 본다.
    engine = split_db("tmi", "tmi_ads", "tmi_admin")
    tables = {
        "tmi": ["media_assets"],
        "tmi_ads": (
            "ad_transactions ad_clicks ad_creatives ad_groups ad_campaigns advertisers"
        ).split(),
        "tmi_admin": ["dq_checks", "dq_check_runs", "activity_hourly", "ad_reach_daily"]
        + ["detection_policies", "moderation_incidents"],
    }
    with engine.begin() as connection:
        for schema, names in tables.items():
            for name in names:
                make(connection, f"{schema}.{name}")
        connection.execute(text("CREATE UNIQUE INDEX tmi_admin.one ON dq_checks (check_id)"))
        put(connection, "tmi_ads.advertisers", id=1, profile_user_id=900, status="active")
        put(
            connection,
            "tmi_ads.ad_campaigns",
            id=1,
            advertiser_id=1,
            objective="traffic",
            bid_type="cpc",
            bid_amount=100,
            daily_budget=10_000,
            total_budget=50_000,
            status="active",
            review_status="approved",
        )
        put(
            connection,
            "tmi_ads.ad_groups",
            id=1,
            campaign_id=1,
            placement="feed",
            frequency_cap_daily=9,
            use_interest=1,
            status="active",
        )
        for creative in (1, 2):
            put(
                connection,
                "tmi_ads.ad_creatives",
                id=creative,
                ad_group_id=1,
                headline="겨울 공모전",
                body="참여해 보세요",
                media_id=5 if creative == 1 else None,
                landing_type="profile",
                landing_post_id=700 + creative,
                link_type="site",
                enabled=1,
                review_status="approved",
                version=1,
            )
        put(connection, "tmi.media_assets", id=5, storage_key="posts/a.jpg")
    return engine


def put(connection, table: str, **row) -> None:
    names = ", ".join(row)
    marks = ", ".join(f":{name}" for name in row)
    row = {
        name: value.replace(tzinfo=None).isoformat(" ") if isinstance(value, datetime) else value
        for name, value in row.items()
    }
    connection.execute(text(f"INSERT INTO {table} ({names}) VALUES ({marks})"), row)


class Books:
    """과금 장부. 실제 서버처럼 거래마다 잔액을 남긴다."""

    def __init__(self, engine) -> None:
        self.engine, self.balance = engine, 0
        self.add(at(DAY - timedelta(days=30)), "virtual_credit", 100_000)

    def add(self, when: datetime, kind: str, amount: int, **more) -> int:
        self.balance += amount
        with self.engine.begin() as connection:
            put(
                connection,
                "tmi_ads.ad_transactions",
                advertiser_id=1,
                type=kind,
                amount=amount,
                balance_after=self.balance,
                created_at=when,
                **more,
            )
            return connection.scalar(text("SELECT MAX(id) FROM tmi_ads.ad_transactions"))

    def charge(self, when: datetime, impression: str, creative: int = 1, amount: int = 100) -> int:
        with self.engine.begin() as connection:
            put(
                connection,
                "tmi_ads.ad_clicks",
                impression_id=impression,
                campaign_id=1,
                creative_id=creative,
                charged=amount,
                clicked_at=when,
            )
        return self.add(
            when,
            "click_charge",
            -amount,
            campaign_id=1,
            creative_id=creative,
            impression_id=impression,
        )

    def cancel(self, when: datetime, charge: int, amount: int = 100) -> None:
        self.add(when, "click_reversal", amount, reverses_id=charge, campaign_id=1, creative_id=1)


# ---- Spark 없이 ----


def test_copies_read_only_real_columns_without_contacts():
    for name, (schema, query) in mart.COPIES.items():
        known = set(columns(name.removeprefix("db_"))) | {"reversed_impression_id"}
        assert {column.split()[0] for column in schema.split(", ")} <= known, name
        assert not re.search(r"contact|reason|created_by|idempotency", query), name


def test_shared_copy_has_the_same_picture_for_every_creative(db):
    """광고 것만 뜨던 사본을 없애도 소재마다 사진 위치가 같다(요청서 1의 사본을 함께 쓴다)."""
    with db.begin() as connection:
        put(connection, "tmi.media_assets", id=6, storage_key="posts/not-an-ad.jpg")
        only_ads = connection.execute(
            text(
                "SELECT c.id, m.storage_key FROM tmi_ads.ad_creatives c LEFT JOIN "
                "(SELECT id, storage_key FROM tmi.media_assets WHERE id IN "
                "(SELECT media_id FROM tmi_ads.ad_creatives WHERE media_id IS NOT NULL)) m "
                "ON m.id = c.media_id"
            )
        ).all()
        linked = connection.execute(text("SELECT id, media_id FROM tmi_ads.ad_creatives")).all()
        schema, query = db_daily.COPIES["db_media_assets"]
        rows = mart.typed(connection, schema, query)
    names = [column.split()[0] for column in schema.split(", ")]
    keys = {row[names.index("id")]: row[names.index("storage_key")] for row in rows}
    assert len(keys) == 2
    assert {creative: keys.get(media) for creative, media in linked} == dict(map(tuple, only_ads))
    assert dict(map(tuple, only_ads)) == {1: "posts/a.jpg", 2: None}


def test_nine_days_are_made_again_and_more_after_a_reversal():
    assert mart.first_day(DAY, None) == DAY - timedelta(days=8)
    charged = DAY - timedelta(days=20)
    assert mart.first_day(DAY, charged) == charged - timedelta(days=8)
    # 정리한 기록이 지워진 날까지는 가지 않는다.
    assert mart.first_day(DAY, DAY - timedelta(days=400)) == DAY - timedelta(days=178)


def test_days_waiting_for_a_missing_day_stay_open():
    days = [DAY - timedelta(days=back) for back in range(12, -1, -1)]
    hole = DAY - timedelta(days=2)
    found = mart.unsettled(days, DAY, set(days) - {hole})
    assert found == [hole - timedelta(days=back) for back in range(8, -1, -1)]
    assert mart.unsettled(days, DAY, set(days)) == []


def test_money_that_cancels_out_is_still_a_gap():
    wanted = {"a": (DAY, 100), "b": (DAY, 200), "c": (DAY, 0)}
    assert not +mart.money_gap(wanted, {"a": (DAY, 100), "b": (DAY, 200)})
    assert mart.money_gap(wanted, {"a": (DAY, 200), "b": (DAY, 100)})[DAY] == 200
    before = DAY - timedelta(days=1)
    assert mart.money_gap(wanted, {"a": (before, 90), "b": (DAY, 200)}) == {before: 10, DAY: 0}
    assert mart.money_gap(wanted, {"a": (DAY, 100)})[DAY] == 200


def test_ledger_rules_and_direct_sums(db):
    books = Books(db)
    first = books.charge(at(DAY), "a")
    books.charge(at(DAY, 13), "b")
    books.cancel(at(DAY + timedelta(days=3)), first)
    assert mart.ledger_checks(db, DAY) == {"DQ-S05": 0, "DQ-S06": 0}
    assert mart.charges(db, DAY, DAY) == {"a": (DAY, 100), "b": (DAY, 100)}
    assert mart.charges(db, DAY, DAY + timedelta(days=3))["a"] == (DAY, 0)
    assert mart.reversed_since(db, DAY + timedelta(days=3)) == DAY
    assert mart.reversed_since(db, DAY) is None
    with db.begin() as connection:
        connection.execute(
            text("UPDATE tmi_ads.ad_transactions SET amount = -90 WHERE impression_id = 'b'")
        )
    assert mart.ledger_checks(db, DAY) == {"DQ-S05": 1, "DQ-S06": 1}


def shown(db, day: date) -> dict[tuple[str, str], tuple[int, bool]]:
    """화면이 읽는 그날의 숫자: (이름, 구분) → (값, 집계 중인지)."""
    query = text("SELECT * FROM tmi_admin.activity_hourly WHERE bucket_start = :at")
    with db.connect() as connection:
        found = connection.execute(query, {"at": at(day, 0).replace(tzinfo=None)}).mappings()
        return {
            (row["metric"].removeprefix("ad_mart_"), row["dimension"]): (
                row["value"],
                bool(row["is_provisional"]),
            )
            for row in found
        }


def test_saving_again_replaces_only_its_own_day(db):
    """다른 작업의 지표와 다른 날은 남고, 집계 중이던 값은 확정으로 바뀐다."""
    row = dict.fromkeys(mart.SHOWN, 0) | {"creative_id": 1, "is_virtual": False}
    row |= {"served": 5, "is_conversion_final": False}
    before = DAY - timedelta(days=1)
    other = {"bucket_start": at(DAY, 0).replace(tzinfo=None), "metric": "sessions"}
    other |= {"dimension": "all", "value": 7, "is_provisional": False, "computed_at": None}
    with db.begin() as connection:
        mart.insert(connection, "activity_hourly", mart.SHOWN_COLUMNS, [other])
    for day in (before, DAY):
        mart.publish(db, day, mart.shown_rows(day, [row], []))
    kept = shown(db, before)
    assert shown(db, DAY)["served", "real:1"] == (5, True)
    final = row | {"served": 4, "spend": None, "is_conversion_final": True}
    mart.publish(db, DAY, mart.shown_rows(DAY, [final], []))
    assert shown(db, DAY) == {
        ("sessions", "all"): (7, False),
        ("served", "real:1"): (4, False),  # 금액을 모르면 행이 없다.
        ("days", "done"): (1, False),
    }
    assert shown(db, before) == kept and kept["spend", "real:1"] == (0, True)


def test_one_creative_in_two_rows_is_added_up(db):
    """소재 목록에 없던 기록이 섞이면 ad_daily에 같은 소재가 두 행으로 나온다."""
    zero = dict.fromkeys(mart.SHOWN, 0) | {"creative_id": 1, "is_virtual": False}
    one = zero | {"served": 5, "clicks": 2, "spend": 200, "is_conversion_final": True}
    two = zero | {"served": 3, "clicks": 1, "spend": 100, "is_conversion_final": False}
    for rows in ([one, two], [two, one]):
        mart.publish(db, DAY, mart.shown_rows(DAY, rows, []))
        assert shown(db, DAY) == {
            ("served", "real:1"): (8, True),
            ("clicks", "real:1"): (3, True),
            ("spend", "real:1"): (300, True),
            ("days", "done"): (3, False),
        }
    mart.publish(db, DAY, mart.shown_rows(DAY, [one, two | {"spend": None}], []))
    assert ("spend", "real:1") not in shown(db, DAY)


def watch_clicks(engine, since: datetime, threshold: int = 50) -> None:
    with engine.begin() as connection:
        rule = {"rule_code": "N09", "target": "user", "severity": "high", "threshold": threshold}
        put(connection, "tmi_admin.detection_policies", id=9, is_active=1, created_at=since, **rule)


def reviews(engine) -> list[tuple]:
    names = "target_id, hit_count, observed_value, evidence"
    query = f"SELECT {names} FROM tmi_admin.moderation_incidents"
    with engine.connect() as connection:
        return [(*row[:3], json.loads(row[3])) for row in connection.execute(text(query))]


def test_heavy_clickers_wait_for_a_person_only_once(db):
    first = {"first_at": at(DAY).replace(tzinfo=None), "spend": 500}
    rows = [
        {"user_id": 1, "clicks": 5, "seen": 10} | first,
        {"user_id": 2, "clicks": 5, "seen": 11} | first,  # 45%
    ]
    assert mart.open_reviews(db, DAY, rows) == 0  # 정책을 켜지 않았다.
    watch_clicks(db, at(DAY))
    assert mart.open_reviews(db, DAY - timedelta(days=1), rows) == 0  # 켜기 전에 끝난 날
    assert mart.open_reviews(db, DAY, rows) == 1
    with db.begin() as connection:
        connection.execute(text("UPDATE tmi_admin.moderation_incidents SET status = 'dismissed'"))
    assert mart.open_reviews(db, DAY, rows) == 0  # 닫은 사건을 다시 열지 않는다.
    assert reviews(db) == [(1, 5, 50, {"date": str(DAY), "seen": 10, "spend": 500})]


def test_later_days_are_kept_for_scoring():
    days = [DAY + timedelta(days=n) for n in range(28)]
    made = training.split_days(days)
    assert Counter(made.values()) == {"train": 20, "valid": 4, "test": 4}
    assert list(made.values()) == sorted(made.values(), key=["train", "valid", "test"].index)
    assert set(training.split_days(days[:2]).values()) == {"train"}
    assert list(training.split_days(days[:3]).values()) == ["train", "valid", "test"]


def test_member_values_are_hidden_unless_personalized():
    """맞춤형 광고를 끈 회원의 행에는 지면과 시간만 남는다."""
    for name in training.PERSONAL:
        assert re.search(
            rf"CASE WHEN s\.is_personalized THEN [^,]*.* END AS {name}\b", training.SAMPLES_SQL
        ), name
    made = set(re.findall(r"AS (f_\w+)", training.SAMPLES_SQL))
    assert made == set(training.PLAIN) | training.PERSONAL.keys()


def test_batch_is_installed():
    install = (ROOT / "infra/jenkins/install_spark.sh").read_text(encoding="utf-8")
    batches = re.search(r"batches=\(([^)]*)\)", install)[1].split()
    for job in batches:
        assert (ROOT / f"infra/systemd/tmi-spark-batch@{job}.timer").is_file(), job
    assert {"ad_mart", "ad_training"} <= set(batches)


# ---- Spark ----

AD_SCHEMA = (
    "event_type STRING, event_id STRING, occurred_at TIMESTAMP, session_id STRING, device STRING, "
    "user_id BIGINT, impression_id STRING, creative_id BIGINT, campaign_id BIGINT, "
    "placement STRING, surface STRING, feed_position INT, exposure_nth INT, visible_ms INT, "
    "max_continuous_ms INT, primary_ms INT, max_visible_ratio DECIMAL(5,4), exit_reason STRING, "
    "slot_index INT, match_reason STRING, is_personalized BOOLEAN"
)


def test_made_up_events_have_the_columns_of_the_lake():
    _, wanted = lake.TABLES["ad_events"]
    names = [re.split(r"\.| AS ", column)[-1] for column in wanted]
    assert [name.split()[0] for name in AD_SCHEMA.split(", ")] == names


class World:
    """clean의 표를 하루씩 쓴다. 이벤트는 (한국 시간 날짜, 값) 순서대로 모은다."""

    def __init__(self, spark, root: Path) -> None:
        self.spark, self.lake = spark, lake.Lake(spark, root.as_uri())
        self.ads, self.follows, self.likes, self.count = [], [], [], 0
        self.comments, self.cards, self.opened = [], [], []

    def ad(self, kind: str, when: datetime, impression, user, session=None, creative=1, **more):
        self.count += 1
        row = dict.fromkeys(name.split()[0] for name in AD_SCHEMA.split(", "))
        if kind == "served":
            row |= {"placement": "feed", "slot_index": 5, "match_reason": "interest"}
            row |= {"is_personalized": user is not None}
        elif kind != "hidden":
            row["session_id"] = session or REAL
        if kind == "exposed":
            row |= {"surface": "home_latest", "feed_position": 6, "visible_ms": 2000}
            row |= {"max_continuous_ms": 2000, "max_visible_ratio": 1.0}
        self.ads.append(
            row
            | {
                "event_type": f"ad.{kind}",
                "event_id": f"e{self.count}",
                "occurred_at": when,
                "user_id": user,
                "impression_id": impression,
                "creative_id": creative,
                "campaign_id": 1,
            }
            | more
        )

    def seen(self, when: datetime, impression, user, **more) -> None:
        self.ad("served", when, impression, user, creative=more.get("creative", 1))
        self.ad("exposed", when + timedelta(seconds=5), impression, user, **more)

    def follow(self, when: datetime, user: int, target: int = 900) -> None:
        self.follows.append((f"f{len(self.follows)}", when, "follow", True, user, target))

    def like(self, when, user, post=701, kind="like", on=True, came=None) -> None:
        """came은 화면이 함께 보낸 글 노출 번호. 광고 카드에서 누르면 없다."""
        self.likes.append((f"l{len(self.likes)}", when, kind, on, user, post, came))

    def comment(self, when, user, post=701, came=None, kind="created") -> None:
        row = (f"c{len(self.comments)}", when, f"comment.{kind}", user, post, came)
        self.comments.append(row)

    def card(self, when: datetime, user: int, impression: str, surface="home_latest") -> None:
        self.cards.append((when, user, REAL, impression, surface))

    def open(self, when: datetime, user: int, impression: str, came: str | None) -> None:
        self.opened.append((when, user, REAL, impression, came))

    def save(self, days, skip=(), without=()) -> None:
        """표마다 한 번에 만들어 하루씩 나눠 쓴다."""
        from pyspark.sql import functions as F

        names = [name.split()[0] for name in AD_SCHEMA.split(", ")]
        loose = AD_SCHEMA.replace("DECIMAL(5,4)", "DOUBLE")
        ads = self.spark.createDataFrame(
            [tuple(row[name] for name in names) for row in self.ads], loose
        )
        ratio = F.col("max_visible_ratio").cast("decimal(5,4)")
        act = (
            "event_id STRING, occurred_at TIMESTAMP, {} STRING, is_added BOOLEAN, "
            "user_id BIGINT, {} BIGINT"
        )
        screen = "occurred_at TIMESTAMP, user_id BIGINT, session_id STRING, impression_id STRING, "
        frames = {
            "ad_events": ads.withColumn("max_visible_ratio", ratio).drop(*without),
            "relations": self.spark.createDataFrame(
                self.follows, act.format("relation_type", "target_user_id")
            ),
            "reactions": self.spark.createDataFrame(
                self.likes, act.format("reaction_type", "post_id") + ", impression_id STRING"
            ),
            "comment_changes": self.spark.createDataFrame(
                self.comments,
                "event_id STRING, occurred_at TIMESTAMP, event_type STRING, author_id BIGINT, "
                "post_id BIGINT, impression_id STRING",
            ),
            "post_exposures": self.spark.createDataFrame(self.cards, screen + "surface STRING"),
            "post_views": self.spark.createDataFrame(
                self.opened, screen + "from_impression_id STRING"
            ),
        }
        for name, added in mart.USED.items():
            frames[name] = frames[name].drop(*(added if without else ()))
        for name, frame in frames.items():
            frame = frame.cache()
            for day in set(days) - set(skip):
                today = lake_daily.kst_day("occurred_at") == F.lit(day)
                self.lake.write(frame.where(today), f"clean/{name}", day)
            frame.unpersist()
        self.media()

    def media(self, day: date = DAY) -> None:
        """db_daily가 뜬 첨부 사본. 광고에 쓰지 않은 것도 들어 있다."""
        schema, _ = db_daily.COPIES["db_media_assets"]
        rows = [
            (5, None, "image", "posts/a.jpg", None, "ready", 0),
            (6, 1, "image", "posts/b.jpg", None, "ready", 0),
        ]
        self.lake.write(self.spark.createDataFrame(rows, schema), mart.MEDIA, day)

    def fact(self, day: date) -> dict[str, dict]:
        rows = self.lake.read(mart.FACT, [day]).drop("served_at", "exposed_at", "clicked_at")
        return {row.impression_id: row.asDict() for row in rows.collect()}


@pytest.fixture
def world(spark, tmp_path, monkeypatch):
    monkeypatch.setattr(mart, "yesterday", lambda: DAY)
    monkeypatch.setattr(training, "yesterday", lambda: DAY)
    return World(spark, tmp_path / "lake")


def days_to(day: date, back: int) -> list[date]:
    return [day - timedelta(days=n) for n in range(back, -1, -1)]


@pytest.mark.slow
def test_the_whole_story(world, spark, db):
    """전환, 무효, 취소, 유실, 숨기기, 가상 회원을 한 번에 본다."""
    books, day = Books(db), DAY - timedelta(days=8)
    second = timedelta(seconds=1)
    # a → b 순서로 누른 뒤 팔로우: 마지막 클릭 b에만 붙는다.
    for hour, name in ((9, "a"), (10, "b")):
        world.seen(at(day, hour), name, 1)
        world.ad("clicked", at(day, hour) + 9 * second, name, 1)
        books.charge(at(day, hour) + 9 * second, name)
    world.follow(at(day, 11), 1)
    # 30초 안에 다른 노출을 다시 누름, 같은 노출을 두 번 누름
    for n, name in enumerate(("c", "d")):
        world.seen(at(day, 9) + n * second, name, 2)
    world.ad("clicked", at(day, 9) + 10 * second, "c", 2)
    world.ad("clicked", at(day, 9) + 20 * second, "c", 2)
    world.ad("clicked", at(day, 9) + 30 * second, "d", 2)
    books.charge(at(day, 9) + 10 * second, "c")
    # 7일이 되는 순간까지는 전환, 넘으면 아님
    for user, name, late in ((3, "e", 0), (4, "f", 1)):
        world.seen(at(day), name, user)
        world.ad("clicked", at(day) + 9 * second, name, user)
        books.charge(at(day) + 9 * second, name)
        world.like(at(day + timedelta(days=7)) + (9 + late) * second, user)
    # 취소한 과금: 무효가 되고 금액이 0, 전환은 앞의 클릭으로 돌아간다.
    for hour, name in ((9, "g"), (10, "h")):
        world.seen(at(day, hour), name, 5)
        world.ad("clicked", at(day, hour) + 9 * second, name, 5)
        last = books.charge(at(day, hour) + 9 * second, name)
    world.follow(at(day, 11), 5)
    books.cancel(at(DAY, 9), last)
    # 내보낸 기록이 유실된 과금, 클릭 기록이 유실된 과금
    world.ad("clicked", at(day), "lost-served", 6)
    books.charge(at(day), "lost-served")
    world.seen(at(day), "lost-click", 7)
    books.charge(at(day, 13), "lost-click")
    # 나가기만 한 것, 30%만 보인 것(ad.viewed가 있을 때만 인정), 숨긴 것, 가상 회원, 비회원
    world.ad("served", at(day), "unseen", 8)
    world.seen(at(day), "third", 9, max_visible_ratio=0.35)
    world.seen(at(day), "large", 10, max_visible_ratio=0.35)
    world.ad("viewed", at(day) + 7 * second, "large", 10)
    world.seen(at(day), "hide", 11)
    world.ad("hidden", at(day, 12.1), None, 11)
    world.seen(at(day), "virtual", 12, session=SIM)
    world.seen(at(day), "guest", None)
    world.seen(at(day), "made-up", 9_000_000_001, session=SIM)
    # 자정을 넘겨 누른 클릭
    world.seen(at(day, 23.99), "midnight", 13)
    world.ad("clicked", at(day, 24.01), "midnight", 13)
    books.charge(at(day, 24.01), "midnight")
    world.follow(at(day + timedelta(days=8), 0), 13)
    world.save(days_to(DAY, 9))

    made = dict(mart.run_day(spark, world.lake, db, DAY))
    # 과금한 지 여드레 뒤에 취소해, 다시 만드는 날이 평소(9일)보다 앞으로 늘었다.
    assert sorted(made) == days_to(DAY, 9)
    fact = world.fact(day)
    assert len(fact) == made[day]["fact_ad_impression"] == 17 and "made-up" not in fact

    def those(column, value=True):
        return {name for name, row in fact.items() if row[column] == value}

    assert those("is_converted") == {"b", "e", "g", "midnight"}
    assert {fact[name]["conversion_type"] for name in ("b", "g")} == {"follow"}
    assert fact["e"]["conversion_type"] == "like"
    assert fact["d"]["invalid_reason"] == "repeat" and fact["h"]["invalid_reason"] == "reversed"
    assert those("is_clicked") - those("is_valid_click") == {"d", "h"}
    assert fact["c"]["click_count"] == 2 and fact["h"]["charged_amount"] == 0
    assert those("charged_amount", 100) == set("abcefg") | {
        "lost-served",
        "lost-click",
        "midnight",
    }
    assert those("is_recovered") == {"lost-served"} and fact["lost-click"]["is_valid_click"]
    assert those("is_exposed", False) == {"unseen", "lost-served"}
    assert those("is_viewable", False) == {"unseen", "lost-served", "third"}
    assert those("is_hidden") == {"hide"} and those("is_virtual") == {"virtual"}
    assert those("is_virtual", None) == {"unseen"}  # 화면 기록이 없어 알 수 없다.
    assert fact["b"]["user_day_nth"] == 2 and fact["b"]["advertiser_id"] == 1
    assert those("is_conversion_final") == set(fact)

    daily = world.lake.read("mart/ad_daily", [day]).collect()
    assert sum(row.spend for row in daily) == 900 and sum(row.served for row in daily) == 17
    assert sum(row.conversions for row in daily) == 4
    assert sum(row.clicks for row in daily) == 9 and sum(row.invalid_clicks for row in daily) == 3
    # 전환은 먼저 한 행동 하나로, 무효 클릭은 이유 하나로 센다. 더하면 전체와 같다.
    assert sum(row.follow_conversions for row in daily) == 3
    assert sum(row.like_conversions for row in daily) == 1
    for name in ("repeat_clicks", "duplicate_clicks", "reversed_clicks"):
        assert sum(row[name] for row in daily) == 1, name
    assert sum(row.net_charges for row in daily) == 9 and sum(row.recovered for row in daily) == 1
    # 화면이 읽는 숫자도 날마다 들어가고, 더하면 표와 같다.
    with db.connect() as connection:
        saved = connection.execute(
            text(
                "SELECT metric, SUM(value), COUNT(*) FROM tmi_admin.activity_hourly "
                "WHERE bucket_start = :day OR metric = 'ad_mart_days' GROUP BY metric"
            ),
            {"day": at(day, 0).replace(tzinfo=None)},
        ).all()
    numbers = {metric: (int(total), count) for metric, total, count in saved}
    assert numbers["ad_mart_days"][1] == 10
    assert numbers["ad_mart_spend"][0] == 900 and numbers["ad_mart_clicks"][0] == 9
    with db.connect() as connection:
        runs = connection.execute(
            text("SELECT DISTINCT check_id, status FROM tmi_admin.dq_check_runs")
        ).all()
    assert {tuple(run) for run in runs} == {
        (name, "pass") for name in ("DQ-U05", "DQ-S05", "DQ-S06", "DQ-S09")
    }


def test_reactions_belong_to_the_ad_they_came_from(world, spark, db):
    """광고 카드와 광고에서 연 글에서 한 반응만, 가장 가까운 앞의 광고 하나에 붙인다."""
    minute = timedelta(minutes=1)
    for user in range(1, 12):
        world.seen(at(DAY), f"a{user}", user)
    # 광고 카드의 좋아요와 저장. 저장을 취소해도 한 것은 한 것이다.
    world.like(at(DAY) + minute, 1)
    world.like(at(DAY) + minute, 1, kind="bookmark")
    world.like(at(DAY) + 2 * minute, 1, kind="bookmark", on=False)
    # 광고를 눌러 연 글 화면에서 쓴 댓글. 고친 것은 새 댓글이 아니다.
    world.card(at(DAY) + minute, 2, "view-2", surface="post_detail")
    world.open(at(DAY) + minute, 2, "view-2", None)
    world.comment(at(DAY) + 2 * minute, 2, came="view-2")
    world.comment(at(DAY) + 2 * minute, 3, kind="updated")
    # 같은 글을 피드에서 보고 한 좋아요, 피드에서 연 글 화면의 댓글
    world.card(at(DAY) + minute, 4, "card-4")
    world.like(at(DAY) + 2 * minute, 4, came="card-4")
    world.card(at(DAY) + minute, 5, "view-5", surface="post_detail")
    world.open(at(DAY) + minute, 5, "view-5", "card-5")
    world.comment(at(DAY) + 2 * minute, 5, came="view-5")
    # 30분이 되기 전과 된 뒤, 광고보다 앞, 다른 글, 좋아요를 끄기만 한 것
    world.like(at(DAY) + 30 * minute - timedelta(seconds=1), 6)
    world.like(at(DAY) + 30 * minute, 7)
    world.like(at(DAY) - minute, 8)
    world.like(at(DAY) + minute, 9, post=702)
    world.like(at(DAY) + minute, 10, on=False)
    # 두 번 보면 뒤의 것에. 아직 화면에 나오지 않은 광고에는 붙이지 않는다.
    world.seen(at(DAY) + 5 * minute, "again", 11)
    world.ad("served", at(DAY) + 6 * minute, "waiting", 11)
    world.like(at(DAY) + 7 * minute, 11)
    world.save(days_to(DAY, 9))
    list(mart.run_day(spark, world.lake, db, DAY))
    fact = world.fact(DAY)

    def those(column):
        return {name for name, row in fact.items() if row[column]}

    assert those("is_liked") == {"a1", "a6", "again"}
    assert those("is_bookmarked") == {"a1"} and those("is_commented") == {"a2"}
    assert len(fact) == 13 and not any(
        None in (r["is_liked"], r["is_commented"]) for r in fact.values()
    )


def test_labels_beyond_the_click(world, spark, db):
    """보지 않은 광고와, 반응을 붙이기 전에 만든 날은 모르는 것으로 둔다."""
    books, days = Books(db), days_to(DAY, 3)
    for day in days:
        for user, name in enumerate(("click", "like", "none", "hide", "short"), 1):
            short = {"max_continuous_ms": 300} if name == "short" else {}
            world.seen(at(day), f"{name}-{day}", user, **short)
        world.ad("clicked", at(day, 12.1), f"click-{day}", 1)
        books.charge(at(day, 12.1), f"click-{day}")
        world.like(at(day, 12.1), 2)
        world.ad("hidden", at(day, 12.1), None, 4)
    world.save(days_to(DAY, 9))
    list(mart.run_day(spark, world.lake, db, DAY))
    before = world.lake.read(mart.FACT, [days[0]]).drop("dt", *mart.REACTED).localCheckpoint()
    world.lake.write(before, mart.FACT, days[0])

    card = training.make(spark, world.lake, days, DAY)
    folder = f"{world.lake.root}/ai/ad_click_training/v={DAY}"
    rows = {row.sample_id: row for row in spark.read.parquet(folder).collect()}

    def labels(name, day):
        return tuple(rows[f"{name}-{day}"][label] for label in training.LABELS)

    assert labels("click", days[1]) == (1, 1, 0, 1) and labels("like", days[1]) == (0, 1, 0, 1)
    assert labels("none", days[1]) == (0, 0, 0, 1) and labels("hide", days[1]) == (0, 0, 1, 1)
    assert labels("short", days[1]) == (None, None, None, 0)
    assert labels("click", days[0]) == (1, None, 0, 1) and labels("none", days[0])[1] is None
    counts = {name: (row["rows"], row["positives"]) for name, row in card["labels"].items()}
    assert counts == {
        "label": (12, 3),
        "label_engaged": (8, 4),
        "label_hidden": (12, 3),
        "label_viewable": (15, 12),
    }
    assert card["labels"]["label_engaged"]["positive_rate"] == 0.5 and card["rows"] == 15
    assert card["splits"]["test"]["positives"] == {
        "label": 1,
        "label_engaged": 2,
        "label_hidden": 1,
        "label_viewable": 4,
    }
    # 정답은 특징에 섞이지 않는다.
    assert not {name for name in card["features"] if "label" in name}


def test_same_numbers_as_the_report(world, spark, db):
    """관리자 리포트가 쓰는 ad_performance.py와 같은 기록에서 같은 수가 나온다(ADS-D4)."""
    rng, messages = random.Random(4), []
    for n in range(400):
        user, creative = rng.randint(1, 12), rng.randint(1, 2)
        when = at(DAY, rng.uniform(1, 22))
        name = f"i{n:03}"
        world.ad("served", when, name, user, creative=creative)
        for back in range(rng.choice((0, 1, 1, 2))):
            shown = {
                "visible_ms": rng.randint(100, 9000),
                "max_visible_ratio": rng.choice((0.2, 0.35, 0.5, 1.0)),
            }
            shown["max_continuous_ms"] = rng.randint(50, shown["visible_ms"])
            world.ad(
                "exposed",
                when + timedelta(seconds=5 + back),
                name,
                user,
                creative=creative,
                **shown,
            )
        if rng.random() < 0.3:
            world.ad("viewed", when + timedelta(seconds=4), name, user, creative=creative)
        for _ in range(rng.choice((0, 0, 1, 2))):
            pressed = when + timedelta(seconds=rng.randint(6, 90))
            world.ad("clicked", pressed, name, user, creative=creative)
    for row in world.ads:
        payload = {
            name: row[name] for name in ("impression_id", "creative_id", "user_id", "visible_ms")
        }
        payload |= {"max_continuous_ms": row["max_continuous_ms"]}
        payload |= {"max_ratio": row["max_visible_ratio"]}
        message = {"event_id": row["event_id"], "event_type": row["event_type"]}
        message |= {"occurred_at": row["occurred_at"].isoformat(), "payload": payload}
        messages.append(message | ({"session_id": REAL} if row["session_id"] else {}))
    campaign = {"id": 1, "bid_type": "cpc", "bid_amount": 100, "daily_budget": 10_000}
    found = old.collect(messages, DAY, {1, 2})
    report = old.summarize(DAY, found, {1: campaign}, {1: 1, 2: 1})

    world.save(days_to(DAY, 9))
    list(mart.run_day(spark, world.lake, db, DAY))
    daily = {row.creative_id: row for row in world.lake.read("mart/ad_daily", [DAY]).collect()}
    for creative in (1, 2):
        hours = [row for row in report["ad_hourly"] if row["creative_id"] == creative]
        for name in ("served", "viewable", "clicks", "invalid_clicks"):
            assert daily[creative][name] == sum(row[name] for row in hours), (creative, name)
        reach = [row for row in report["ad_reach_daily"] if row["creative_id"] == creative]
        assert daily[creative].reach == len(reach)
    tired = {
        (row.creative_id, row.nth): (row.exposed, row.viewable)
        for row in world.lake.read("mart/ad_fatigue_daily", [DAY]).collect()
    }
    assert tired == {
        (row["creative_id"], row["nth"]): (row["exposed"], row["viewable"])
        for row in report["ad_exposure_daily"]
    }


@pytest.mark.slow
def test_advertiser_sees_what_the_request_describes(world, spark, db):
    """요청서 4의 2장. 소재 1(A)은 클릭이 많고 소재 2(B)는 팔로우가 많다. 이벤트부터 두 API까지."""
    books, day, second = Books(db), DAY - timedelta(days=8), timedelta(seconds=1)

    def press(when, name, user, creative, valid=True):
        world.ad("clicked", when, name, user, creative=creative)
        if valid:
            books.charge(when, name, creative)

    for user in range(1, 51):
        # A를 네 번 본다. 네 번째는 50명 가운데 20명만 유효 노출이다.
        for nth in range(1, 5):
            short = {"max_continuous_ms": 300} if nth == 4 and user > 20 else {}
            world.seen(at(day, 8 + nth), f"a{user}-{nth}", user, creative=1, **short)
        world.seen(at(day, 15), f"b{user}", user, creative=2)
    for user in range(1, 11):
        press(at(day, 9.1), f"a{user}-1", user, 1)
    for user in (1, 2, 3):  # 30초 안에 A의 다른 노출을 다시 누름
        press(at(day, 9.1) + 20 * second, f"a{user}-2", user, 1, valid=False)
    press(at(day, 9.1) + 5 * second, "a4-1", 4, 1, valid=False)  # 같은 노출을 거듭 누름
    for user in range(21, 27):
        press(at(day, 15.1), f"b{user}", user, 2)
    world.follow(at(day + timedelta(days=1)), 1)
    world.like(at(day + timedelta(days=1)), 2, post=701)
    for user in range(21, 25):
        world.follow(at(day + timedelta(days=6)), user)
    # 가상 회원의 클릭과, 화면 기록이 없어 누구인지 알 수 없는 과금, 취소한 과금
    world.seen(at(day), "virtual", 90, session=SIM)
    world.ad("clicked", at(day, 12.1), "virtual", 90, session=SIM)
    books.charge(at(day, 12.1), "virtual")
    world.ad("served", at(day), "unknown", 91)
    books.charge(at(day, 12.1), "unknown")
    world.seen(at(day), "undone", 92, session=SIM)
    books.cancel(at(day, 14), books.charge(at(day, 12.1), "undone"))
    world.save(days_to(DAY, 9))
    list(mart.run_day(spark, world.lake, db, DAY))

    with Session(db) as session:
        spent = {
            name: admin_mart.read(session, day, day, "creative", name)["total"]["spend"]
            for name in ("real", "virtual", "unknown")
        }
        ledger = session.scalar(
            text("SELECT -SUM(amount) FROM tmi_ads.ad_transactions WHERE type LIKE 'click_%'")
        )
        assert spent == {"real": 1600, "virtual": 100, "unknown": 100}
        assert sum(spent.values()) == ledger  # 셋으로 나눠도 거래 기록과 1원도 다르지 않다.
        mine = insights.read(session, 1, day, day, "creative", "real")
        theirs = admin_mart.read(session, day, day, "creative", "real")
    a, b = mine["items"]
    assert (a["id"], b["id"]) == (1, 2) and mine["state"] == theirs["state"] == "ready"
    assert a["clicks"] == 10 > b["clicks"] == 6
    assert (a["follows"], a["likes"], b["follows"], b["likes"]) == (1, 1, 4, 0)
    assert (a["invalid_clicks"], a["repeat_clicks"], a["duplicate_clicks"]) == (4, 3, 1)
    assert (a["spend"], b["spend"]) == (1000, 600)  # 무효 클릭 네 번은 금액에 없다.
    assert a["fatigue"] == {"drop_pct": 60.0, "review": True, "days": 1} and b["fatigue"] is None
    assert a["final"] and b["final"] and mine["final_until"] == day
    same = {"invalid": "invalid_clicks", "repeated": "repeat_clicks"}
    same |= {"duplicated": "duplicate_clicks", "reversed": "reversed_clicks"}
    for ours, row in zip(
        [*mine["items"], mine["total"]], [*theirs["rows"], theirs["total"]], strict=True
    ):
        for name in ours.keys() & row.keys() - {"name"}:
            assert ours[name] == row[name], name
        assert all(ours[there] == row[here] for here, there in same.items())


def test_only_valid_clicks_of_members_are_reviewed(world, spark, db):
    books, second = Books(db), timedelta(seconds=1)
    watch_clicks(db, at(DAY - timedelta(days=30)))

    def look(user, clicks, total, gap=60 * second, **more):
        for n in range(total):
            when, name = at(DAY, 9) + n * gap, f"{user}-{n}"
            world.seen(when, name, user, **more)
            if n < clicks:
                world.ad("clicked", when + second, name, user, **more)
                if gap > mart.REPEAT_CLICK or n == 0:
                    books.charge(when + second, name)

    look(1, 5, 8)  # 63%
    look(2, 5, 12)  # 42%
    look(3, 4, 4)  # 모두 눌렀지만 횟수가 적다.
    look(4, 6, 6, gap=10 * second)  # 30초 안에 거듭 눌러 유효한 클릭은 하나다.
    look(None, 6, 6)  # 비회원은 누구인지 모른다.
    world.save(days_to(DAY, 9))
    list(mart.run_day(spark, world.lake, db, DAY))
    assert reviews(db) == [(1, 5, 62.5, {"date": str(DAY), "seen": 8, "spend": 500})]


@pytest.mark.slow
def test_wrong_money_keeps_the_old_table(world, spark, db, monkeypatch):
    books = Books(db)
    world.seen(at(DAY), "a", 1)
    world.ad("clicked", at(DAY, 12.1), "a", 1)
    books.charge(at(DAY, 12.1), "a")
    world.save(days_to(DAY, 9))
    list(mart.run_day(spark, world.lake, db, DAY))
    before = world.fact(DAY)
    real = mart.charges
    monkeypatch.setattr(
        mart, "charges", lambda *args: {k: (d, n + 1) for k, (d, n) in real(*args).items()}
    )
    world.seen(at(DAY, 13), "b", 1)
    world.save([DAY])
    with pytest.raises(SystemExit, match="DQ-S09"):
        list(mart.run_day(spark, world.lake, db, DAY))
    assert world.fact(DAY) == before
    monkeypatch.setattr(mart, "charges", real)
    list(mart.run_day(spark, world.lake, db, DAY))
    assert world.fact(DAY).keys() == {"a", "b"}


@pytest.mark.slow
def test_a_failed_save_keeps_the_table_and_is_done_again(world, spark, db, monkeypatch):
    Books(db)
    world.seen(at(DAY - timedelta(days=1)), "a", 1)
    world.seen(at(DAY), "b", 1)
    world.save(days_to(DAY, 9))
    real, failed = mart.publish, DAY - timedelta(days=1)

    def broken(engine, day, rows):
        if day == failed:
            raise OperationalError("INSERT", {}, Exception("끊김"))
        return real(engine, day, rows)

    monkeypatch.setattr(mart, "publish", broken)
    with pytest.raises(SystemExit, match=str(failed)):
        list(mart.run_day(spark, world.lake, db, DAY))
    assert world.fact(failed).keys() == {"a"} and world.fact(DAY).keys() == {"b"}
    assert not shown(db, failed) and shown(db, DAY)["served", "real:1"][0] == 1
    monkeypatch.setattr(mart, "publish", real)
    list(mart.run_day(spark, world.lake, db, DAY))
    assert shown(db, failed)["served", "real:1"][0] == 1


@pytest.mark.slow
def test_open_days_and_rows_from_before_the_new_columns(world, spark, db):
    """7일이 안 됐거나 사이가 비면 잠정이다. 이유를 남기기 전의 기록은 비워 둔다."""
    old_day = DAY - timedelta(days=8)
    for day in days_to(DAY, 8):
        world.seen(at(day), f"seen-{day}", 1)
        world.seen(at(day), f"click-{day}", 2)
        world.ad("clicked", at(day, 12.1), f"click-{day}", 2)
    hole = DAY - timedelta(days=3)
    world.save(days_to(DAY, 9), skip=[hole], without=mart.ADDED)
    made = dict(mart.run_day(spark, world.lake, db, DAY))
    assert hole not in made
    assert not any(row["is_conversion_final"] for row in world.fact(old_day).values())
    waiting = shown(db, old_day)
    assert waiting["served", "real:1"] == (2, True) and not shown(db, hole)
    world.save([hole])  # 빠졌던 날이 채워지면 확정된다.
    list(mart.run_day(spark, world.lake, db, DAY))
    assert all(row["is_conversion_final"] for row in world.fact(old_day).values())
    assert shown(db, old_day) == {key: (value, False) for key, (value, _) in waiting.items()}
    assert shown(db, DAY - timedelta(days=1))["served", "real:1"] == (2, True)
    recent = world.fact(DAY - timedelta(days=1))
    assert {name[:4]: row["is_conversion_final"] for name, row in recent.items()} == {
        "seen": True,
        "clic": False,
    }
    assert {row["match_reason"] for row in recent.values()} == {None}
    assert {row["match_reason"] for row in world.fact(hole).values()} == {"interest"}


@pytest.mark.slow
def test_pictures_come_from_the_shared_copy(world, spark, db, monkeypatch):
    """첨부 사본이 없으면 아무것도 쓰지 않고 멈추고, 생기면 이어서 만든다."""
    Books(db)
    world.seen(at(DAY), "a", 1)
    with monkeypatch.context() as patch:
        patch.setattr(World, "media", lambda self: None)
        world.save(days_to(DAY, 9))
    monkeypatch.setattr(mart, "yesterday", lambda: DAY)
    with pytest.raises(SystemExit, match="db_daily"):
        list(mart.run_day(spark, world.lake, db, DAY))
    assert not world.lake.has(mart.CATALOG, DAY) and not world.lake.has(mart.LEDGER, DAY)

    world.media()
    list(mart.run_day(spark, world.lake, db, DAY))
    rows = world.lake.read(mart.CATALOG, [DAY]).collect()
    assert {row.creative_id: row.image_key for row in rows} == {1: "posts/a.jpg", 2: None}
    assert not world.lake.has("raw/db_ad_media", DAY)
    # 지난날을 나중에 다시 만들 때는 그날의 사본이 없어도 가장 새 사본을 쓴다.
    before = DAY - timedelta(days=1)
    list(mart.run_day(spark, world.lake, db, before))
    rows = world.lake.read(mart.CATALOG, [before]).collect()
    assert {row.image_key for row in rows} == {"posts/a.jpg", None}


def test_only_copies_are_saved_when_the_events_did_not_pass(world, spark, db, monkeypatch):
    """소재 정보는 다시 뜰 수 없어 남기고, 분석 표는 만들지 않는다."""

    def refuse(*_):
        raise SystemExit("DQ-C04")

    Books(db)
    world.seen(at(DAY), "a", 1)
    world.save(days_to(DAY, 9))
    monkeypatch.setattr(mart, "require", refuse)
    with pytest.raises(SystemExit, match="DQ-C04"):
        list(mart.run_day(spark, world.lake, db, DAY))
    assert world.lake.has(mart.CATALOG, DAY) and not world.lake.has(mart.FACT, DAY)


def test_training_rows_know_only_the_past(world, spark, db):
    books = Books(db)
    days = days_to(DAY, 5)
    for day in days:
        world.seen(at(day, 9), f"one-{day}", 1)
        world.seen(at(day, 10), f"two-{day}", 1)
        world.ad("clicked", at(day, 10.1), f"two-{day}", 1)
        books.charge(at(day, 10.1), f"two-{day}")
        world.seen(at(day, 9), f"sim-{day}", 2, session=SIM)
        world.seen(at(day, 9), f"guest-{day}", None)
        world.ad("served", at(day, 9), f"unseen-{day}", 3)
        world.seen(at(day, 9), f"x-{day}", 4)
        world.seen(at(day, 9), f"y-{day}", 4)
        for n, name in enumerate(("x", "y")):
            world.ad("clicked", at(day, 9.1) + timedelta(seconds=n), f"{name}-{day}", 4)
    world.save(days_to(DAY, 9))
    list(mart.run_day(spark, world.lake, db, DAY))
    card = training.make(spark, world.lake, days, DAY)
    folder = f"{world.lake.root}/ai/ad_click_training/v={DAY}"
    rows = {row.sample_id: row for row in spark.read.parquet(folder).collect()}

    used = days[:-1]  # 마지막 날은 자정을 넘긴 클릭을 아직 모른다.
    assert card["missing_days"] == [str(DAY)] and card["rows"] == len(rows) == 5 * len(used)
    assert card["excluded"] == {"not_exposed": 5, "invalid_click": 5}
    assert card["labels"]["label"]["positives"] == 2 * len(used) and card["members"] == {
        "real": 20,
        "virtual": 5,
    }
    assert {name for name in rows if name.startswith("y-")} == set()
    first, second = rows[f"one-{used[1]}"], rows[f"two-{used[1]}"]
    assert (first.f_user_day_nth, second.f_user_day_nth) == (1, 2)
    assert (first.label, second.label) == (0, 1)
    # 첫날은 지난 기록이 없고, 둘째 날은 첫날의 실제 회원 노출 다섯 번 중 두 번만 안다.
    assert rows[f"one-{used[0]}"].f_creative_prev_ctr is None
    assert (first.f_creative_prev_viewable, first.f_creative_prev_ctr) == (5, 0.4)
    assert rows[f"sim-{used[1]}"].f_creative_prev_ctr == 0
    guest = rows[f"guest-{used[1]}"]
    assert all(guest[name] is None for name in training.PERSONAL)
    assert (guest.f_placement, guest.f_hour, guest.f_slot_index) == ("feed", 9, 5)
    assert card["place_and_time_only"] == len(used)
    assert [rows[f"one-{day}"].split for day in used] == ["train"] * 3 + ["valid", "test"]
    assert "user_id" not in first.asDict()

    saved = world.lake.fs.open(world.lake.hadoop.Path(f"{folder}/_card.json"))
    raw = spark._jvm.org.apache.commons.io.IOUtils.toString(saved, "UTF-8")
    saved.close()
    assert json.loads(raw) == card
    with pytest.raises(SystemExit, match="이미 만들었습니다"):
        training.make(spark, world.lake, days, DAY)


@pytest.mark.slow
def test_today_is_shown_early_and_replaced_at_dawn(world, spark, db, tmp_path, monkeypatch):
    """낮의 잠정값은 오늘 폴더에만 쓰고, 같은 기록이면 새벽 값과 숫자가 같다."""
    books, before = Books(db), DAY - timedelta(days=1)
    past = world.lake
    for user in range(1, 21):
        world.seen(at(before, 9), f"old{user}", user)
        world.seen(at(DAY, 9), f"new{user}", user, creative=1 + user % 2)
    for name, user, day in (("old1", 1, before), ("new2", 2, DAY), ("new3", 3, DAY)):
        creative = 1 if day == before else 1 + user % 2
        world.ad("clicked", at(day, 9.1), name, user, creative=creative)
        books.charge(at(day, 9.1), name, creative)
    world.follow(at(DAY, 10), 1)  # 어제 클릭의 전환. 오늘 행에는 넣지 않는다.
    world.follow(at(DAY, 10), 2)
    world.save([before])
    world.media(before)
    monkeypatch.setattr(mart, "yesterday", lambda: before)
    list(mart.run_day(spark, past, db, before))
    settled = shown(db, before)
    kept = {path: path.stat().st_mtime_ns for path in (tmp_path / "lake").rglob("*.parquet")}

    today = today_search.Today(past, (tmp_path / "today").as_uri(), DAY)
    world.lake = today
    world.save([DAY])
    monkeypatch.setattr(today_search, "yesterday", lambda: before)
    for _ in range(2):  # 3시간 뒤에 다시 세도 겹치지 않는다.
        today_search.save_ads(today, db, DAY)
    early = shown(db, DAY)
    clicks = [value for (name, _), (value, _) in early.items() if name == "clicks"]
    assert sum(clicks) == 2 and early["follow_conversions", "real:1"][0] == 1
    assert all(open_ for (name, _), (_, open_) in early.items() if name != "days")
    assert shown(db, before) == settled
    assert kept == {
        path: path.stat().st_mtime_ns for path in (tmp_path / "lake").rglob("*.parquet")
    }

    # 자정을 넘기거나 거래 기록이 어긋나면 보이던 값을 그대로 둔다.
    with monkeypatch.context() as patch:
        patch.setattr(today_search, "yesterday", lambda: DAY)
        with pytest.raises(SystemExit, match="끝나"):
            today_search.save_ads(today, db, DAY)
        patch.setattr(mart, "ledger_checks", lambda *_: {"DQ-S05": 1})
        with pytest.raises(SystemExit, match="거래 기록"):
            today_search.save_ads(today, db, DAY)
    assert shown(db, DAY) == early

    world.lake = past
    world.save([DAY])
    monkeypatch.setattr(mart, "yesterday", lambda: DAY)
    list(mart.run_day(spark, past, db, DAY))
    late = shown(db, DAY)
    assert {key: value for key, (value, _) in late.items()} == {
        key: value for key, (value, _) in early.items()
    }


@pytest.mark.parametrize("ready", [True, False])
def test_ads_are_counted_even_when_search_fails(monkeypatch, tmp_path, ready):
    """검색을 저장하지 못해도 정리한 광고 기록이 있으면 광고는 센다. 실패는 그대로 알린다."""
    from unittest.mock import MagicMock

    made = MagicMock()
    made.has.return_value = ready
    saved = []
    for name, value in {
        "create_engine": lambda _: None,
        "session": lambda _: MagicMock(),
        "Lake": lambda *_: None,
        "Today": lambda *_: made,
        "recorded": lambda *_: MagicMock(__enter__=lambda _: {}, __exit__=lambda *_: False),
        "utcnow": lambda: datetime(2026, 12, 10, 3, 20),
        "yesterday": lambda: DAY - timedelta(days=1),
        "build": MagicMock(side_effect=SystemExit("검색어 없음")),
        "save_ads": lambda *_: saved.append(1) or 1,
    }.items():
        monkeypatch.setattr(today_search, name, value)
    for name in ("ANALYTICS_DATABASE_URL", "LAKE_DIR", "TODAY_DIR"):
        monkeypatch.setenv(name, "x")
    with pytest.raises(SystemExit, match="검색어"):
        today_search.main()
    assert len(saved) == ready
    made.clear.assert_called_once()
