"""매일 자동 등록 (transforms/hive_daily.py). Spark 없이 표·날짜 고르기와 실패 처리만 본다."""

import sys
from datetime import date, timedelta
from types import ModuleType, SimpleNamespace

import hive_catalog as hive
import hive_daily as daily_reg
import pytest

D = date(2026, 12, 29)


def test_days_for_is_yesterday_and_day_before():
    assert daily_reg.days_for(D) == [date(2026, 12, 28), D]


def test_chosen_needs_explicit_known_built_tables():
    tables = {
        "clean.a": {"status": "built"},
        "mart.b": {"status": "built"},
        "raw.events": {"status": "built"},
        "clean.p": {"status": "planned"},
    }
    for empty in (None, "", "  ", ", ,"):
        with pytest.raises(hive.CatalogError, match="HIVE_TABLES"):
            daily_reg.chosen(tables, empty)
    assert daily_reg.chosen(tables, "all") == ["clean.a", "mart.b"]
    assert daily_reg.chosen(tables, " clean.a , mart.b ") == ["clean.a", "mart.b"]
    with pytest.raises(hive.CatalogError, match="두 번"):
        daily_reg.chosen(tables, "clean.a,clean.a")
    # 오타, 두 단계 표, 아직 만들지 않은 표는 Spark를 켜기 전에 멈춘다(CODEX 16:20 재현).
    for wrong in ("clean.a,clean.aa", "raw.events", "clean.p"):
        with pytest.raises(hive.CatalogError, match="등록할 수 없는"):
            daily_reg.chosen(tables, wrong)


def test_first_registration_compares_the_two_days_before_anything():
    """처음 등록할 때 #518처럼 이름이 바뀐 두 날짜를 각각 CREATE로 계획하지 않는다."""
    old = hive.from_schema(
        "clean.post_hashtags", [("post_id", "bigint"), ("position", "int")], [("dt", "date")]
    )
    new = hive.from_schema(
        "clean.post_hashtags", [("post_id", "bigint"), ("tag_position", "int")], [("dt", "date")]
    )
    seen = {D - timedelta(days=1): old, D: new}
    called = []
    out = daily_reg.register_all(
        ["clean.post_hashtags"],
        [D, D - timedelta(days=1)],
        lambda n, d: True,
        lambda n, d: called.append(d) or ["CREATE"],
        False,
        lambda n, d: seen[d],
        hive.drift,
    )
    assert [o.status for o in out] == ["failed"] and called == []
    assert "tag_position" in out[0].detail
    # 맨 뒤에 열이 더해진 것은 괜찮다.
    more = hive.from_schema(
        "clean.post_hashtags",
        [("post_id", "bigint"), ("position", "int"), ("x", "int")],
        [("dt", "date")],
    )
    seen[D] = more
    out = daily_reg.register_all(
        ["clean.post_hashtags"],
        [D - timedelta(days=1), D],
        lambda n, d: True,
        lambda n, d: ["CREATE"],
        False,
        lambda n, d: seen[d],
        hive.drift,
    )
    assert [o.status for o in out] == ["planned", "planned"]


def test_register_all_keeps_going_after_one_table_fails():
    calls = []

    def ready(name, day):
        return not (name == "clean.dim" or (name == "clean.a" and day == D))

    def register(name, day):
        calls.append((name, day))
        if name == "clean.bad":
            raise hive.CatalogError("열 순서가 바뀜")
        return [] if name == "clean.same" else ["ALTER TABLE x"]

    out = daily_reg.register_all(
        ["clean.a", "clean.bad", "clean.dim", "clean.same"],
        [D, D - timedelta(days=1)],
        ready,
        register,
        True,
    )
    got = [(o.table, o.day.day, o.status) for o in out]
    assert got == [
        ("clean.a", 28, "registered"),
        ("clean.a", 29, "not_ready"),
        ("clean.bad", 28, "failed"),  # 실패하면 그 표의 남은 날은 건너뜀
        ("clean.dim", 28, "not_ready"),
        ("clean.dim", 29, "not_ready"),
        ("clean.same", 28, "unchanged"),
        ("clean.same", 29, "unchanged"),
    ]
    assert ("clean.bad", D) not in calls
    assert "열 순서" in out[2].detail
    assert daily_reg.report(out) == 1


def test_a_late_folder_is_registered_the_next_day():
    """앞 배치가 늦어 폴더가 없으면 실패가 아니고, 다음 날 그제 폴더로 등록한다."""
    folders, done = {D - timedelta(days=1)}, set()

    def register(name, day):
        steps = [] if day in done else ["ALTER TABLE x"]
        done.add(day)
        return steps

    def run(day):
        return daily_reg.register_all(
            ["mart.a"], daily_reg.days_for(day), lambda n, d: d in folders, register, True
        )

    first = run(D)
    assert [o.status for o in first] == ["registered", "not_ready"]
    assert daily_reg.report(first) == 0
    folders |= {D, D + timedelta(days=1)}
    assert [o.status for o in run(D + timedelta(days=1))] == ["registered", "registered"]
    assert D in done


def test_register_all_without_apply_only_plans():
    out = daily_reg.register_all(
        ["clean.a"], [D], lambda n, d: True, lambda n, d: ["CREATE"], False
    )
    assert [o.status for o in out] == ["planned"]
    assert daily_reg.report(out) == 0


def test_ready_errors_count_as_failure():
    def ready(name, day):
        raise RuntimeError("namenode 응답 없음")

    out = daily_reg.register_all(["clean.a"], [D], ready, lambda n, d: [], True)
    assert out[0].status == "failed" and "namenode" in out[0].detail


@pytest.mark.parametrize("uri", [None, "thrift://hive:9083"])
def test_spark_without_a_metastore_address_stops(monkeypatch, uri):
    """주소가 없으면 Spark가 임시 Metastore에 등록하고 성공으로 끝난다."""
    given, stopped = {}, []
    conf = SimpleNamespace(get=lambda key: given.get("spark.hadoop." + key))
    spark = SimpleNamespace(
        sparkContext=SimpleNamespace(_jsc=SimpleNamespace(hadoopConfiguration=lambda: conf)),
        conf=SimpleNamespace(set=lambda *args: None),
        stop=lambda: stopped.append(1),
    )
    builder = SimpleNamespace(getOrCreate=lambda: spark)
    builder.appName = lambda name: builder
    builder.enableHiveSupport = lambda: builder
    builder.config = lambda key, value: given.update({key: value}) or builder
    fake = ModuleType("pyspark.sql")
    fake.SparkSession = SimpleNamespace(builder=builder)
    monkeypatch.setitem(sys.modules, "pyspark", ModuleType("pyspark"))
    monkeypatch.setitem(sys.modules, "pyspark.sql", fake)
    monkeypatch.delenv(hive.METASTORE_ENV, raising=False)
    if uri:
        monkeypatch.setenv(hive.METASTORE_ENV, uri)
        assert hive.session("t") is spark
    else:
        with pytest.raises(hive.CatalogError, match="Metastore 주소가 없습니다"):
            hive.session("t")
    assert bool(stopped) is (uri is None)
