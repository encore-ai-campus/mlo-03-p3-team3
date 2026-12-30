"""하루 배치의 실행 부분이 같은 인자에 같은 앱 이름, 계산 날짜, 실행 이력, Kafka 옵션을 쓰는지 본다.

계산은 가짜로 바꾸고 Spark와 Kafka에는 접속하지 않는다.
"""

import importlib
import re
import sys
from datetime import date, datetime, timedelta
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest.mock import MagicMock

import pytest
from sqlalchemy import create_engine, event, text

TRANSFORMS = Path(__file__).resolve().parents[4] / "data-pipelines/transforms"
sys.path.insert(0, str(TRANSFORMS))
import daily  # noqa: E402
import lake  # noqa: E402
import late  # noqa: E402

NOW = datetime(2026, 12, 30, 20)  # 한국 시간 12월 31일 05시
DAY, BEFORE, LATE = date(2026, 12, 30), date(2026, 12, 29), date(2026, 12, 28)
DAILY = ["ad_mart", "feed_daily", "lake_daily"]
COPIES = ["db_daily", "creator_weekly", "safety_daily"]
TRAINING = ["ad_training", "feed_ranking"]
AGAIN = ["members_daily", "trend_daily", "usage_daily"]
JOBS = [*DAILY, *COPIES, *TRAINING, *AGAIN, "content_hourly", "virtual_members"]


class Read(Exception):
    """Kafka를 읽기 직전에 멈추고 옵션을 준다."""


class Spark:
    """SparkSession.builder와 세션을 함께 흉내 내고 부른 순서를 남긴다."""

    def __init__(self, log, stop_at_read=False):
        self.log, self.sparkContext = log, self
        self.read, self.stop_at_read = self, stop_at_read

    def appName(self, name):
        self.log.append(("app", name))
        return self

    def config(self, key, value):
        self.log.append(("config", key, value))
        return self

    def getOrCreate(self):
        return self

    def setLogLevel(self, level):
        self.log.append(("level", level))

    def format(self, kind):
        assert kind == "kafka"
        return self

    def options(self, **values):
        self.log.append(("kafka", values))
        if self.stop_at_read:
            raise Read
        return self

    def load(self):
        return MagicMock()

    def stop(self):
        self.log.append(("stop",))


@pytest.fixture
def snapshot(tmp_path, monkeypatch, capsys):
    """작업 하나를 돌리고 밖에서 보이는 것을 모두 모은다."""
    log = []
    fake = ModuleType("pyspark.sql")
    fake.SparkSession = SimpleNamespace(builder=Spark(log))
    fake.functions = MagicMock()
    monkeypatch.setitem(sys.modules, "pyspark", ModuleType("pyspark"))
    monkeypatch.setitem(sys.modules, "pyspark.sql", fake)
    monkeypatch.setitem(sys.modules, "pyspark.sql.functions", fake.functions)
    url = f"sqlite:///{(tmp_path / 'main.db').as_posix()}"
    for name in ("ANALYTICS_DATABASE_URL", "VIRTUAL_MEMBERS_DATABASE_URL"):
        monkeypatch.setenv(name, url)
    monkeypatch.setenv("LAKE_DIR", "hdfs:///")
    monkeypatch.setenv("MEMBER_DAYS_DIR", "hdfs:///clean/member_days")
    monkeypatch.setenv("KAFKA_BOOTSTRAP_SERVERS", "kafka:9092")
    monkeypatch.delenv("KAFKA_SECURITY_PROTOCOL", raising=False)
    monkeypatch.delenv("IS_BACKFILL", raising=False)
    monkeypatch.setattr(daily, "utcnow", lambda: NOW)
    monkeypatch.setattr(lake.Lake, "__init__", lambda self, spark, root: log.append(("lake", root)))
    monkeypatch.setattr(lake.Lake, "prune", lambda self, *args: log.append(("prune", *args)))

    from sqlalchemy.engine import Engine

    def attach(connection, _record):
        connection.execute("ATTACH DATABASE ? AS tmi_admin", (str(tmp_path / "admin.db"),))

    event.listen(Engine, "connect", attach)
    db = create_engine(url)
    with db.begin() as first:
        first.execute(
            text(
                "CREATE TABLE tmi_admin.pipeline_runs (id INTEGER PRIMARY KEY, job, partition_dt, "
                "is_backfill, status, rows_written, started_at, ended_at)"
            )
        )

    def run(name, *argv, broken=False):
        job = importlib.import_module(name)
        monkeypatch.setattr(job, "utcnow", lambda: NOW, raising=False)

        def call(kind, result):
            def made(*args, **_):
                seen = [a for a in args if isinstance(a, date | datetime | list)]
                log.append((kind, *seen))
                if broken:
                    raise RuntimeError("계산 실패")
                return result

            return made

        def put(kind, result):
            monkeypatch.setattr(job, kind, call(kind, result))

        if name in DAILY:
            put("run_day", iter([(BEFORE, {"a": 2}), (DAY, {"a": 3, "b": 1000})]))
        elif name in COPIES:
            put("run_day", {"a": 3, "b": 1000})
        elif name in TRAINING:
            put("make", {"rows": 7, "positives": 3, "labels": {"click": {"positives": 2}}})
        elif name in AGAIN:
            found = call("late_days", [LATE, BEFORE])
            monkeypatch.setattr(late, "late_days", found)
            monkeypatch.setattr(job, "late_days", found, raising=False)
            put("work", 4)
        if name == "lake_daily":
            monkeypatch.setattr(job.mart, "save_funnel", call("save_funnel", 5))
        elif name == "members_daily":
            put("collect", None)
            store = SimpleNamespace(has=lambda day: True)
            monkeypatch.setattr(job, "Store", lambda spark, root: log.append(("s", root)) or store)
        elif name == "content_hourly":
            put("oldest", datetime(2026, 12, 29, 3, 20))
            events = MagicMock()
            events.cache().select().distinct().collect.return_value = [SimpleNamespace(post_id=9)]
            put("events_in", events)
            put("types_of", {9: "text"})
            put("count", [dict.fromkeys(job.COUNTS.values(), 2)])
            put("save", 6)
        elif name == "virtual_members":
            put("find", [1, 2])
            put("build", 2)
        monkeypatch.setattr(sys, "argv", [name, *argv])
        ended = None
        try:
            job.main()
        except (SystemExit, RuntimeError) as reason:
            ended = f"{type(reason).__name__}: {reason}"
        with db.connect() as saved:
            rows = saved.execute(
                text(
                    "SELECT job, partition_dt, is_backfill, status, rows_written "
                    "FROM tmi_admin.pipeline_runs ORDER BY id"
                )
            ).all()
        printed = re.sub(r"\d+초", "N초", "".join(capsys.readouterr()))
        return SimpleNamespace(
            log=list(log), ended=ended, runs=[tuple(row) for row in rows], printed=printed
        )

    run.log = log
    yield run
    event.remove(Engine, "connect", attach)
    db.dispose()


def kinds(found, kind):
    return [entry[1:] for entry in found.log if entry[0] == kind]


ROWS = dict.fromkeys(DAILY, 1005) | dict.fromkeys(COPIES, 1003) | dict.fromkeys(TRAINING, 7)
ROWS |= dict.fromkeys(AGAIN, 4) | {"lake_daily": 1010, "content_hourly": 6, "virtual_members": 2}


@pytest.mark.parametrize("name", JOBS)
def test_scheduled_run(snapshot, name):
    found = snapshot(name)
    day = {"content_hourly": date(2026, 12, 31)}.get(name, BEFORE if name in TRAINING else DAY)
    app = "tmi-" + name.replace("_", "-")
    assert found.ended is None
    assert kinds(found, "app") == [(app if name == "content_hourly" else f"{app} {day}",)]
    assert kinds(found, "config") == [
        ("spark.sql.session.timeZone", "UTC"),
        ("spark.sql.shuffle.partitions", "4"),
    ]
    assert kinds(found, "level") == [("WARN",)] and found.log[-1] == ("stop",)
    assert (name, str(day), 0, "success", ROWS[name]) in found.runs
    assert all(run[2] == 1 for run in found.runs if run[1] != str(day))


@pytest.mark.parametrize("name", AGAIN)
def test_late_days_are_counted_only_without_a_date(snapshot, name):
    found = snapshot(name)
    # 회원 수는 늦은 날을 포함하는 뒤의 날도 함께 센다.
    assert sorted(run[1] for run in found.runs) == ["2026-12-28", "2026-12-29", "2026-12-30"]
    snapshot.log.clear()
    asked = snapshot(name, "--date", str(BEFORE))
    assert kinds(asked, "work") == [(BEFORE,)] and not kinds(asked, "late_days")
    assert asked.runs[-1][:2] == (name, str(BEFORE)) and len(asked.runs) == 4


@pytest.mark.parametrize("name", [*DAILY, "creator_weekly", *AGAIN, "content_hourly", *TRAINING])
def test_unfinished_day_never_starts(snapshot, name):
    found = snapshot(name, "--date", "2026-12-31" if name != "content_hourly" else "2027-01-01")
    assert found.ended.startswith("SystemExit: ")
    assert not found.log and not found.runs


@pytest.mark.parametrize("name", JOBS)
def test_failure_is_recorded(snapshot, name):
    found = snapshot(name, broken=True)
    assert found.ended == "RuntimeError: 계산 실패"
    if name != "virtual_members":  # 명단은 이력을 남기기 전에 읽는다.
        assert found.runs[-1][3:] == ("failed", 0)
    # 여기서 세션을 직접 닫으면 YARN이 실패한 작업을 성공으로 적을 수 있다.
    assert (("stop",) in found.log) == (name in ("creator_weekly", "safety_daily"))


def test_kafka_reads_start_at_the_asked_day(snapshot, monkeypatch):
    import content_hourly
    import lake_daily
    import members_daily
    import trend_daily
    import usage_daily

    log = snapshot.log
    spark = Spark(log, stop_at_read=True)
    store = SimpleNamespace(has=lambda day: False)
    for job in (members_daily, trend_daily, usage_daily, lake_daily):
        monkeypatch.setattr(job, "utcnow", lambda: NOW)
    since = daily.bounds(DAY)[0]
    for read in (
        lambda: members_daily.collect(spark, store, DAY),
        lambda: trend_daily.work(spark, None, DAY),
        lambda: usage_daily.work(spark, None, DAY),
        lambda: lake_daily.received(spark, DAY),
        lambda: late.arrived(spark, "g", "a,b", since),
    ):
        with pytest.raises(Read):
            read()
    snapshot("content_hourly")
    found = [entry[1] for entry in log if entry[0] == "kafka"]
    millis = str(int(since.timestamp() * 1000))
    activity = "tmi.activity.recorded.v1"
    first = str(int(since.timestamp() * 1000) - 4 * 86_400_000)  # Kafka에서 읽을 수 있는 가장 앞날
    topics = ",".join(lake.TOPICS)
    assert [(o["kafka.group.id"], o["subscribe"], o["startingTimestamp"]) for o in found] == [
        (members_daily.GROUP, activity, millis),
        (trend_daily.GROUP, f"tmi.posts.changed.v1,{activity}", first),
        (usage_daily.GROUP, activity, millis),
        (lake_daily.GROUP, topics, millis),
        ("g", "a,b", millis),
        (content_hourly.GROUP, content_hourly.TOPICS, "1798513200000"),
    ]
    common = {
        "kafka.bootstrap.servers": "kafka:9092",
        "kafka.security.protocol": "PLAINTEXT",
        "startingOffsets": "earliest",
        "startingOffsetsByTimestampStrategy": "latest",
        "failOnDataLoss": "false",
    }
    varying = {"kafka.group.id", "subscribe", "startingTimestamp"}
    for options in found:
        extra = {"includeHeaders": "true"} if options["subscribe"] == topics else {}
        assert {k: v for k, v in options.items() if k not in varying} == common | extra
