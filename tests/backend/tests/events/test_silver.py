"""하루 배치가 Kafka 대신 clean을 읽어도 결과가 같은지(transforms/silver.py)와, 읽으면 안 되는 날.

비교 시험은 예전에 Kafka를 읽던 코드를 여기에 남겨 같은 메시지로 표를 두 번 만든다.
"""

import json
import random
import re
from datetime import date, datetime, timedelta
from pathlib import Path

import lake_daily
import members_daily as members
import pytest
import silver
import trend_daily as trend
import usage_daily as usage
import usage_hourly
from daily import FAKE_IDS, SERVED, SIMULATED, bounds, fake
from post_surge import TOPIC
from search_rank_hourly import kafka_searches, ranking_minutes
from sqlalchemy import text

from tests.batch import columns, make, rows

ROOT = Path(__file__).resolve().parents[4]
EXAMPLES = ROOT / "contracts/events/examples"
DAY = date(2026, 12, 29)
BEFORE = DAY - timedelta(days=1)
MINUTE = timedelta(minutes=1)
TABLES = ("activity_hourly", "search_hourly", trend.KEYWORDS, trend.PAIRS)


@pytest.fixture
def db(split_db, monkeypatch):
    engine = split_db("tmi", "tmi_admin")
    with engine.begin() as connection:
        make(connection, "tmi.search_keywords", "id INTEGER, normalized, review_status")
        for table in (*TABLES, "pipeline_runs", "dq_check_runs", "dq_checks"):
            make(connection, f"tmi_admin.{table}")
        words = [{"id": n, "word": f"검색어{n}"} for n in range(1, 6)]
        connection.execute(
            text("INSERT INTO tmi.search_keywords VALUES (:id, :word, 'approved')"), words
        )
    monkeypatch.setattr(silver, "SINCE", DAY - timedelta(days=30))
    for module in (silver, trend, members):
        monkeypatch.setattr(module, "yesterday", lambda: DAY)
    return engine


def ran(engine, job: str, day: date, status: str = "success", at: str = "2026-12-29 19:20") -> None:
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO tmi_admin.pipeline_runs (job, partition_dt, status, started_at) "
                "VALUES (:job, :day, :status, :at)"
            ),
            {"job": job, "day": day, "status": status, "at": at},
        )


def checked(engine, day: date, at: str = "2026-12-29 19:21", **status: str) -> None:
    results = [
        {"id": name, "day": day, "at": at, "status": status.get(name[3:], "pass")}
        for name in silver.CRITICAL
    ]
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO tmi_admin.dq_check_runs (check_id, partition_dt, status, run_at) "
                "VALUES (:id, :day, :status, :at)"
            ),
            [row for row in results if row["status"] != "missing"],
        )


class Saved:
    """clean.events가 있는 날만 아는 저장소."""

    def __init__(self, *days: date):
        self.days = days

    def has(self, table: str, day: date) -> bool:
        return table == silver.EVENTS and day in self.days


# ---- 읽으면 안 되는 날 ----


def test_a_day_is_read_only_after_lake_daily_passed(db):
    assert "clean/events" in silver.problem(Saved(), db, DAY)
    assert "clean/x" in silver.problem(Saved(DAY), db, DAY, "clean/x")
    assert "기록 없음" in silver.problem(Saved(DAY), db, DAY)
    ran(db, "lake_daily", DAY)
    assert "DQ-C03" in silver.problem(Saved(DAY), db, DAY)  # 검사 결과가 없다.
    checked(db, DAY)
    assert silver.problem(Saved(DAY), db, DAY) is None


@pytest.mark.parametrize("status", ["fail", "error", "missing"])
@pytest.mark.parametrize("check", ["C03", "C04", "U03"])
def test_a_critical_check_that_did_not_pass_stops_the_batch(db, check, status):
    ran(db, "lake_daily", DAY)
    checked(db, DAY, **{check: status})
    with pytest.raises(SystemExit, match=f"DQ-{check}"):
        silver.require(Saved(DAY), db, DAY)


@pytest.mark.parametrize("status", ["failed", "running"])
def test_the_last_run_counts_even_when_older_checks_passed(db, status):
    """clean을 바꾸다 멈추면 검사 결과는 앞 실행의 것이 남아 있다."""
    ran(db, "lake_daily", DAY)
    checked(db, DAY)
    ran(db, "lake_daily", DAY, status)
    with pytest.raises(SystemExit, match=status):
        silver.require(Saved(DAY), db, DAY)


def test_past_days_filled_at_once_need_only_their_checks(db):
    checked(db, BEFORE)
    assert silver.problem(Saved(BEFORE), db, BEFORE) is None


def test_only_days_rebuilt_after_the_last_success_are_counted_again(db):
    days = [DAY - timedelta(days=n) for n in range(9)]
    for day in days:
        checked(db, day)
    ran(db, "usage_daily", days[2], at="2026-12-29 20:40")  # 다시 만든 뒤에 이미 셌다.
    ran(db, "usage_daily", days[3], at="2026-12-28 20:40")  # 센 뒤에 다시 만들었다.
    ran(db, "usage_daily", days[4], "failed", at="2026-12-29 20:40")
    ran(db, "trend_daily", days[5], at="2026-12-29 20:40")
    expected = sorted(day for day in days[1:8] if day != days[2])
    assert silver.rebuilt(db, "usage_daily", DAY) == expected


def test_days_counted_from_kafka_change_only_when_late_events_arrive(db, monkeypatch):
    """처음 켠 새벽에는 어제만 센다. 이미 확정한 날은 새로 늦은 기록이 온 날만 바꾼다."""
    first = date(2026, 12, 31)
    monkeypatch.setattr(silver, "SINCE", first)
    past = [first - timedelta(days=n) for n in range(1, 8)]
    for day in past:  # 예전 순서: 세고 나서 50분 뒤에 lake_daily가 돌았다.
        ran(db, "members_daily", day, at=f"{day} 19:30")
        checked(db, day, at=f"{day + timedelta(days=1)} 20:20")
    checked(db, past[0], at="2026-12-31 19:21")  # 그제는 늦은 기록이 없어도 다시 만든다.
    assert silver.rebuilt(db, "members_daily", first) == []

    checked(db, past[2], at="2026-12-31 19:21")  # 28일의 기록이 새로 왔다.
    assert silver.rebuilt(db, "members_daily", first) == [past[2]]

    ran(db, "members_daily", past[2], at="2026-12-31 19:30")
    ran(db, "members_daily", first, at="2026-12-31 19:30")
    checked(db, first, at="2027-01-01 19:21")
    assert silver.rebuilt(db, "members_daily", first + timedelta(days=1)) == [first]
    checked(db, past[0], at="2027-01-01 19:21")
    assert silver.rebuilt(db, "members_daily", first + timedelta(days=1)) == [past[0], first]


def test_lake_daily_runs_before_the_batches_that_read_clean():
    def at(job: str) -> tuple[int, int]:
        timer = ROOT / f"infra/systemd/tmi-spark-batch@{job}.timer"
        found = re.search(r"OnCalendar=\S+ (\d+):(\d+):00 Asia/Seoul", timer.read_text("utf-8"))
        return int(found[1]), int(found[2])

    readers = [
        path.stem
        for path in (ROOT / "data-pipelines/transforms").glob("*.py")
        if re.search(r"^\s*from silver import", path.read_text("utf-8"), re.M)
        and path.stem != "late"  # 배치가 함께 쓰는 함수다.
    ]
    daily = {"members_daily", "trend_daily", "usage_daily", "ad_mart", "feed_daily", "safety_daily"}
    assert set(readers) == daily | {"creator_weekly"}
    assert all(at("lake_daily") < at(job) for job in readers)


def test_member_ids_kept_before_clean_existed_are_still_used(db):
    class Kept:
        def has(self, day):
            return True

        def write(self, *_):
            raise AssertionError("남겨 둔 조각을 바꾸면 안 됩니다.")

    members.collect(Saved(), Kept(), db, BEFORE)
    with pytest.raises(
        SystemExit, match="clean.events"
    ):  # 어제 것은 남은 조각으로 대신하지 않는다.
        members.collect(Saved(), Kept(), db, DAY)


# ---- 예전에 Kafka를 읽던 코드 ----


def old_activity(messages, day: date):
    from pyspark.sql import functions as F

    start, end = (F.lit(at.strftime("%Y-%m-%d %H:%M:%S")).cast("timestamp") for at in bounds(day))
    events = usage_hourly.events_in(messages.where(F.col("topic") == TOPIC))
    return events.where((F.col("at") >= start) & (F.col("at") < end)).dropDuplicates(["event_id"])


def old_members(messages, day: date) -> set[int]:
    from pyspark.sql import functions as F

    schema = (
        "event_type STRING, occurred_at TIMESTAMP, session_id STRING, "
        "payload STRUCT<user_id: BIGINT>"
    )
    event = F.from_json("value", schema).alias("e")
    start, end = (F.lit(at.strftime("%Y-%m-%d %H:%M:%S")).cast("timestamp") for at in bounds(day))
    found = (
        messages.where(F.col("topic") == TOPIC)
        .select(event)
        .where((F.col("e.occurred_at") >= start) & (F.col("e.occurred_at") < end))
        .where(~F.col("e.event_type").isin(*SERVED))
        .where(~F.expr(fake("e.session_id", "e.payload.user_id")))
        .select("e.payload.user_id")
        .where("user_id IS NOT NULL")
        .distinct()
    )
    return {row.user_id for row in found.collect()}


def old_posts(messages, first: date, last: date):
    from pyspark.sql import functions as F

    schema = (
        "event_type STRING, payload STRUCT<post_id: BIGINT, author_id: BIGINT, status: STRING, "
        "version: BIGINT, tags: ARRAY<STRING>, created_at: TIMESTAMP>"
    )
    newest = F.max_by(F.struct("author_id", "status", "tags", "created_at"), "version").alias("p")
    return (
        messages.where(F.col("topic") == trend.POSTS)
        .select(F.from_json("value", schema).alias("e"))
        .select("e.payload.*")
        .where(F.col("post_id").isNotNull() & F.col("version").isNotNull())
        .groupBy("post_id")
        .agg(newest)
        .select("p.*")
        .where((F.col("status") == "active") & F.col("author_id").isNotNull())
        .select(
            trend.local_day(F.col("created_at")).alias("day"),
            "author_id",
            F.array_distinct("tags").alias("tags"),
        )
        .where(F.col("day").between(F.lit(first), F.lit(last)))
    )


def old_searches(messages, days):
    from pyspark.sql import functions as F

    start, end = (at.replace(tzinfo=None) for at in (bounds(min(days))[0], bounds(max(days))[1]))
    searches = kafka_searches(messages.where(F.col("topic") == TOPIC))
    return ranking_minutes(searches, start, end).select(
        trend.local_day(F.col("minute")).alias("day"),
        F.col("user_id").alias("who"),
        F.col("keyword_id").alias("term"),
    )


# ---- 같은 입력으로 비교 ----


class Kafka:
    """계약의 예시로 만든 메시지. 받은 시각은 일어난 지 1초 뒤다."""

    def __init__(self, seed: int = 7):
        self.random, self.sent = random.Random(seed), []

    def send(self, name: str, at: datetime, *, delay=timedelta(seconds=1), event=None, **payload):
        [path] = EXAMPLES.glob(f"{name}.v*.json")
        body = json.loads(path.read_text(encoding="utf-8"))
        body |= {"event_id": f"e{len(self.sent)}", "occurred_at": at.isoformat()}
        if "received_at" in body:
            body["received_at"] = (at + delay).isoformat()
        body |= event or {}
        body["payload"] |= payload
        topic = (
            trend.POSTS if name.startswith("post.") and "author_id" in body["payload"] else TOPIC
        )
        self.sent.append((topic, at + delay, body))
        return body

    def again(self, body: dict, delay=timedelta(seconds=5)) -> None:
        topic, at, _ = next(row for row in self.sent if row[2] is body)
        self.sent.append((topic, at + delay, body))

    def busy_day(self, day: date) -> None:
        """모든 활동 이벤트, 회원과 비회원, 여러 시간대, 글과 검색을 섞는다."""
        start, pick = bounds(day)[0], self.random
        acts = "post.exposed post.viewed video.watched search.refined search.result_clicked "
        acts += "ad.viewed ad.exposed ad.clicked ad.hidden ad.served feed.served search.served "
        acts += "like.added like.removed bookmark.added post.not_interested"
        for number, name in enumerate(acts.split() * 12):
            at = start + timedelta(seconds=pick.randrange(86_000))
            user = pick.randrange(1, 40)
            named = [path for path in EXAMPLES.glob(f"{name}.v*.json")][0].read_text("utf-8")
            event = {"session_id": f"s{user % 25}"} if '"session_id"' in named else {}
            guest = event and number % 5 == 0
            surface = pick.choice(["home_recommended", "home_latest", "post_detail"])
            more = {"surface": surface} if '"surface"' in named else {}
            self.send(name, at, event=event, user_id=None if guest else user, **more)
        for number in range(120):
            at = start + timedelta(seconds=pick.randrange(86_000))
            found = {"keyword_id": pick.randrange(1, 6), "result_count": pick.randrange(3)}
            found |= {
                "search_id": f"{day}-{number}",
                "scope": pick.choice(["all", "posts", "users"]),
            }
            self.send("search.completed", at, user_id=pick.choice([None, *range(1, 30)]), **found)
        for number in range(60):
            at = start + timedelta(seconds=pick.randrange(80_000))
            post = {"post_id": day.day * 1000 + number, "author_id": pick.randrange(1, 25)}
            post |= {"tags": pick.sample(["러닝", "한강", "야식", "여행"], pick.randrange(4))}
            post |= {"version": 1, "status": "active", "created_at": at.isoformat()}
            self.send("post.created", at, **post)
            if number % 6 == 0:
                hidden = {"version": 2, "status": "hidden", "tags": []}
                self.send("post.hidden", at + MINUTE, **post | hidden)
            elif number % 6 == 1:
                self.send("post.updated", at + MINUTE, **post | {"version": 2, "tags": ["여행"]})

    def raw(self, spark):
        from pyspark.sql import functions as F

        listed = [
            (topic, 0, number, at, json.dumps(body))
            for number, (topic, at, body) in enumerate(self.sent)
        ]
        schema = "topic STRING, partition INT, offset BIGINT, timestamp TIMESTAMP, value STRING"
        return spark.createDataFrame(listed, schema).withColumn("value_text", F.col("value"))

    def refine(self, spark, store, received: date = DAY) -> None:
        """received까지 받은 것으로 lake_daily처럼 이틀을 정리한다."""
        from pyspark.sql import functions as F

        raw = self.raw(spark).withColumn("dt", lake_daily.kst_day("timestamp"))
        judged = lake_daily.judged(raw.where(F.col("dt") <= F.lit(received)), received)
        lake_daily.refine(store, judged, [BEFORE, DAY], [BEFORE, DAY])


def table(engine, name: str) -> list[tuple]:
    skipped = {"id", "computed_at"}
    kept = [column for column in columns(name) if column not in skipped]
    found = [tuple(row[column] for column in kept) for row in rows(engine, name)]
    return sorted(found, key=str)


def results(engine, store, monkeypatch, kafka: Kafka | None = None) -> dict[str, object]:
    """세 작업의 결과. kafka를 주면 예전처럼 그 메시지에서 읽는다."""
    with monkeypatch.context() as patch:
        if kafka:
            messages = kafka.raw(store.spark).cache()
            patch.setattr(usage, "activity", lambda _lake, day: old_activity(messages, day))
            patch.setattr(trend, "posts_of", lambda _lake, *span: old_posts(messages, *span))
            patch.setattr(trend, "searches_of", lambda _lake, days: old_searches(messages, days))
            found = old_members(messages, DAY)
        else:
            kept = members.members_of(silver.activity(store, DAY)).collect()
            found = {row.user_id for row in kept}
        usage.work(store, engine, DAY)
        trend.work(store, engine, DAY)
    return {name: table(engine, name) for name in TABLES} | {"members": found}


@pytest.fixture
def ready(db):
    for day in (BEFORE, DAY):
        ran(db, "lake_daily", day)
        checked(db, day)
    return db


def test_tables_are_the_same_as_when_kafka_was_read(spark, store, ready, monkeypatch):
    kafka = Kafka()
    kafka.busy_day(BEFORE)
    kafka.busy_day(DAY)
    for body in [body for _, _, body in kafka.sent][::40]:  # 다시 보낸 것
        kafka.again(body)
    noon = bounds(DAY)[0] + timedelta(hours=12)
    test_member = {"session_id": f"{SIMULATED}-1"}
    kafka.send("post.exposed", noon, event=test_member, user_id=FAKE_IDS + 2)
    kafka.send("post.viewed", noon, event=test_member, user_id=501)  # 가입한 가상 회원
    # 검색에는 session_id가 없어 시험 회원도 활동 회원에는 든다. 검색 수에서만 뺀다.
    kafka.send("search.completed", noon, user_id=FAKE_IDS + 1, search_id="fake", keyword_id=1)
    kafka.send("follow.created", noon, follower_id=502, followee_id=1)
    kafka.refine(spark, store)

    old = results(ready, store, monkeypatch, kafka)
    new = results(ready, store, monkeypatch)
    for name in old:
        assert new[name] == old[name], name
    # 비어서 같은 것이 아니다.
    assert all(len(new[name]) >= 3 for name in new)
    assert 501 in new["members"] and not {502, FAKE_IDS + 2} & new["members"]


def test_what_clean_leaves_out(spark, store, ready, monkeypatch):
    """값이 달라지는 경우. 바뀌면 USAGE_HOURLY.md의 설명도 고친다."""
    kafka = Kafka()
    start, end = bounds(DAY)
    noon = start + timedelta(hours=12)
    kafka.send("post.viewed", noon, user_id=1)
    kafka.send("post.viewed", end - MINUTE, delay=2 * MINUTE, user_id=2)  # 자정을 넘겨 도착
    kafka.send("post.viewed", noon, event={"device": None}, user_id=3)  # 꼭 있어야 할 값이 비었다.
    kafka.send("post.viewed", noon, event={"schema_version": 9}, user_id=4)  # 모르는 버전
    first = kafka.send("post.viewed", start - MINUTE, user_id=5)
    kafka.send("post.viewed", start + MINUTE, event={"event_id": first["event_id"]}, user_id=5)
    kafka.refine(spark, store)
    messages = kafka.raw(spark)

    def seen() -> set[int]:
        return {row.user_id for row in members.members_of(silver.activity(store, DAY)).collect()}

    assert old_members(messages, DAY) == {1, 2, 3, 4, 5}
    assert seen() == {1}
    # 다음 날 받은 기록까지 정리하면 자정을 넘긴 것이 들어온다. rebuilt가 그날을 다시 세게 한다.
    kafka.refine(spark, store, DAY + timedelta(days=1))
    assert seen() == {1, 2}


def test_a_post_hidden_after_midnight_leaves_the_next_morning(spark, store, ready):
    kafka = Kafka()
    noon = bounds(DAY)[0] + timedelta(hours=12)
    post = {"post_id": 1, "author_id": 7, "tags": ["러닝"], "created_at": noon.isoformat()}
    kafka.send("post.created", noon, version=1, status="active", **post)
    late = bounds(DAY)[1] + MINUTE
    kafka.send("post.hidden", late, version=2, status="hidden", **post | {"tags": []})
    kafka.refine(spark, store)
    assert old_posts(kafka.raw(spark), DAY, DAY).count() == 0
    assert trend.posts_of(store, DAY, DAY).count() == 1


def test_nothing_is_written_when_the_day_did_not_pass(spark, store, ready):
    kafka = Kafka()
    kafka.busy_day(DAY)
    kafka.refine(spark, store)
    checked(ready, DAY, C04="fail")
    for job in (usage, trend):
        with pytest.raises(SystemExit, match="DQ-C04"):
            job.work(store, ready, DAY)
    with pytest.raises(SystemExit, match="DQ-C04"):
        members.collect(store, members.Store(spark, store.path("clean/member_days")), ready, DAY)
    assert not any(rows(ready, name) for name in TABLES)
    assert not members.Store(spark, store.path("clean/member_days")).has(DAY)


def test_batches_run_from_start_to_finish(spark, store, ready, monkeypatch):
    """어제를 계산하고, lake_daily가 다시 만든 그제도 다시 센 뒤 실행 기록을 남긴다."""
    with ready.begin() as connection:
        make(connection, "tmi.users", "id INTEGER, role, created_at")
        make(connection, "tmi_admin.retention_cohort")
    kafka = Kafka()
    kafka.busy_day(BEFORE)
    kafka.busy_day(DAY)
    kafka.refine(spark, store)
    monkeypatch.setenv("LAKE_DIR", store.root)
    monkeypatch.setenv("MEMBER_DAYS_DIR", store.path("clean/member_days"))
    monkeypatch.setenv("ANALYTICS_DATABASE_URL", "unused")
    monkeypatch.setattr("sys.argv", ["batch"])
    monkeypatch.setattr(type(spark), "stop", lambda _spark: None)
    monkeypatch.setattr("daily.create_engine", lambda _url: ready)
    monkeypatch.setattr("late.yesterday", lambda: DAY)
    for job in (members, trend, usage):
        monkeypatch.setattr(job, "yesterday", lambda: DAY, raising=False)
        job.main()
        runs = [run for run in rows(ready, "pipeline_runs") if run["job"] == job.JOB]
        found = {(run["partition_dt"], run["status"], run["is_backfill"]) for run in runs}
        assert found == {(str(DAY), "success", 0), (str(BEFORE), "success", 1)}
        assert all(run["rows_written"] > 0 for run in runs)
        assert silver.rebuilt(ready, job.JOB, DAY) == []  # 바뀐 것이 없으면 다시 세지 않는다.
    assert {row["metric"] for row in rows(ready, "activity_hourly")} == {
        *usage.HOURLY,
        *members.WINDOWS,
    }
