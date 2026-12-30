"""레이크 표의 Hive 등록 문장 (transforms/hive_catalog.py). Spark 없이 문장과 멈추는 조건만 본다."""

import sys
from datetime import date
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "data-pipelines/transforms"))
import hive_catalog as hive  # noqa: E402

SEARCHES = [
    ("search_id", "string"),
    ("occurred_at", "timestamp"),
    ("user_id", "bigint"),
    ("result_count", "int"),
    ("max_visible_ratio", "decimal(5,4)"),
    ("dt", "date"),  # Spark가 폴더에서 읽어 붙인 파티션 열
]


def searches(fields=SEARCHES, comment="TMI lake table clean.searches") -> hive.Table:
    return hive.from_schema("clean.searches", fields, [("dt", "date")], comment)


def test_create_is_external_without_host_and_keeps_files():
    sql = hive.create_sql(searches())
    assert sql.startswith("CREATE EXTERNAL TABLE IF NOT EXISTS `clean`.`searches` (")
    assert "`max_visible_ratio` DECIMAL(5,4)" in sql
    assert "PARTITIONED BY (\n    `dt` DATE\n)" in sql
    assert "LOCATION '/clean/searches'" in sql
    assert "'external.table.purge'='false'" in sql and "'tmi.layer'='clean'" in sql
    # 파티션 열은 본문 열에 두 번 들어가지 않는다.
    assert sql.count("`dt`") == 1
    assert "GRANT" not in sql.upper() and "chmod" not in sql


def test_logical_nameservice_only():
    table = searches()
    assert "LOCATION 'hdfs://tmicluster/clean/searches'" in hive.create_sql(
        table, "hdfs://tmicluster"
    )
    for bad in ("hdfs://192.168.0.214:8020", "hdfs://master-01.local", "hdfs://nn:8020", "/clean"):
        with pytest.raises(hive.CatalogError):
            hive.create_sql(table, bad)


def test_partition_folder_keeps_equal_sign_and_is_idempotent():
    sql = hive.add_partition_sql(searches(), hive.day_partitions(date(2026, 12, 29)))
    assert sql == (
        "ALTER TABLE `clean`.`searches` ADD IF NOT EXISTS PARTITION (`dt`='2026-12-29') "
        "LOCATION '/clean/searches/dt=2026-12-29'"
    )
    assert "%3D" not in sql


@pytest.mark.parametrize("value", ["2026-12-29/x", "a=b", ""])
def test_partition_value_cannot_escape_folder(value):
    with pytest.raises(hive.CatalogError):
        hive.add_partition_sql(searches(), {"dt": value})


def test_partition_columns_must_match_table():
    with pytest.raises(hive.CatalogError):
        hive.add_partition_sql(searches(), {"dt": "2026-12-29", "event_type": "post.viewed"})


def test_reserved_names_are_backquoted_and_quotes_escaped():
    fields = [("partition", "int"), ("offset", "bigint"), ("note", "string")]
    table = hive.from_schema("raw.sample", fields, [("dt", "date")], "작은 'x' 따옴표")
    sql = hive.create_sql(table)
    for name in ("partition", "offset"):
        assert name in hive.RESERVED and f"`{name}` " in sql
    assert "COMMENT '작은 \\'x\\' 따옴표'" in sql
    assert '"' not in sql  # ANSI_QUOTES를 켠 Metastore에서도 뜻이 같다


@pytest.mark.parametrize(
    ("spark", "want"),
    [
        ("array<string>", "ARRAY<STRING>"),
        ("map<string,bigint>", "MAP<STRING,BIGINT>"),
        (
            "struct<user_id:bigint,tags:array<string>,score:decimal(10,2)>",
            "STRUCT<`user_id`:BIGINT,`tags`:ARRAY<STRING>,`score`:DECIMAL(10,2)>",
        ),
    ],
)
def test_nested_types(spark, want):
    assert hive.hive_type(spark) == want


@pytest.mark.parametrize("spark", ["timestamp_ntz", "void", "interval day", "char(3)"])
def test_unknown_type_stops(spark):
    with pytest.raises(hive.CatalogError):
        hive.hive_type(spark)


def test_names_must_be_snake_case_in_known_layers():
    for bad in ("warehouse.searches", "clean.Searches", "clean.", "searches"):
        with pytest.raises(hive.CatalogError):
            hive.from_schema(bad, [("a", "int")], [])
    with pytest.raises(hive.CatalogError):
        hive.from_schema("clean.x", [("Bad Name", "int")], [])
    with pytest.raises(hive.CatalogError):
        hive.from_schema("clean.x", [("a", "int"), ("a", "bigint")], [])


def test_new_table_then_partition_needs_success():
    found = searches()
    day = hive.day_partitions(date(2026, 12, 29))
    steps = hive.plan(found, None, day, done=True)
    assert steps[0].startswith("CREATE EXTERNAL TABLE") and "ADD IF NOT EXISTS" in steps[1]
    with pytest.raises(hive.CatalogError, match="_SUCCESS"):
        hive.plan(found, None, day, done=False)


def test_same_schema_only_registers_the_day():
    steps = hive.plan(searches(), searches(), hive.day_partitions(date(2026, 12, 29)), True)
    assert len(steps) == 1 and steps[0].startswith("ALTER TABLE `clean`.`searches` ADD IF")


def test_column_added_at_the_end_follows():
    grown = searches([*SEARCHES[:-1], ("latency_ms", "bigint"), ("dt", "date")])
    [add, part] = hive.plan(grown, searches(), {"dt": "2026-12-30"}, True)
    assert add == "ALTER TABLE `clean`.`searches` ADD COLUMNS (\n    `latency_ms` BIGINT\n)"
    assert "dt='2026-12-30'" in part.replace("`", "")


@pytest.mark.parametrize(
    ("fields", "why"),
    [
        ([f for f in SEARCHES if f[0] != "user_id"], "바뀌었습니다"),  # 가운데 열이 빠짐
        ([(n, "string" if n == "user_id" else k) for n, k in SEARCHES], "타입"),
        ([SEARCHES[1], SEARCHES[0], *SEARCHES[2:]], "바뀌었습니다"),  # 순서
        (SEARCHES[:3] + [("dt", "date")], "없는 열"),  # 끝 열이 빠짐
    ],
)
def test_schema_drift_stops_without_changes(fields, why):
    with pytest.raises(hive.CatalogError, match=why):
        hive.plan(searches(fields), searches(), {"dt": "2026-12-30"}, True)


def test_partition_type_change_stops():
    other = hive.from_schema("clean.searches", SEARCHES, [("dt", "string")])
    with pytest.raises(hive.CatalogError, match="파티션"):
        hive.drift(searches(), other)


def test_comment_comes_from_registry_and_retiring_tables_are_refused():
    tables = {
        "clean.searches": {"row": "검색 한 번", "status": "built"},
        "raw.members_db": {"row": "회원 한 명의 하루", "status": "retiring", "use": "raw.db_users"},
    }
    assert hive.table_comment("clean.searches", tables) == (
        "TMI lake table clean.searches. Row meaning: contracts/lake/tables.json"
    )
    with pytest.raises(hive.CatalogError, match="한 행의 뜻"):
        hive.table_comment("clean.blank", {"clean.blank": {"status": "built"}})
    with pytest.raises(hive.CatalogError, match="없애는 중"):
        hive.table_comment("raw.members_db", tables)
    with pytest.raises(hive.CatalogError, match="tables.json"):
        hive.table_comment("clean.unknown", tables)


def test_every_registered_table_name_is_valid():
    for name in hive.registry():
        hive.split_name(name)


def registered(**changes) -> hive.Registered:
    values = {
        "table": searches(),
        "kind": "EXTERNAL",
        "location": "hdfs://tmi/clean/searches",
        "purge": "false",
    }
    return hive.Registered(**(values | changes))


def test_missing_database_is_created_at_layer_folder():
    steps = hive.plan(searches(), None, {"dt": "2026-12-29"}, True, database=None)
    assert steps[0] == "CREATE DATABASE IF NOT EXISTS `clean` LOCATION '/clean'"
    assert steps[1].startswith("CREATE EXTERNAL TABLE") and len(steps) == 3


def test_database_in_another_folder_stops():
    hive.plan(searches(), None, None, True, database="hdfs://tmi/clean")
    with pytest.raises(hive.CatalogError, match="데이터베이스 위치"):
        hive.plan(searches(), None, None, True, database="hdfs://tmi/user/hive/warehouse/clean.db")


def test_existing_external_table_with_nameservice_location_passes():
    steps = hive.plan(searches(), registered(), {"dt": "2026-12-29"}, True, database="/clean")
    assert len(steps) == 1 and "ADD IF NOT EXISTS" in steps[0]


@pytest.mark.parametrize(
    ("changes", "why"),
    [
        ({"kind": "MANAGED"}, "EXTERNAL"),
        ({"location": "hdfs://tmi/user/hive/warehouse/clean.db/searches"}, "위치"),
        ({"location": "file:/clean/searches"}, "위치"),
        ({"purge": "true"}, "purge"),
    ],
)
def test_existing_table_that_could_lose_or_misread_files_stops(changes, why):
    with pytest.raises(hive.CatalogError, match=why):
        hive.plan(searches(), registered(**changes), {"dt": "2026-12-29"}, True)


def test_nameservice_must_match_when_given():
    old = registered(location="hdfs://other/clean/searches")
    with pytest.raises(hive.CatalogError, match="위치"):
        hive.plan(searches(), old, None, True, base="hdfs://tmi")
    hive.plan(searches(), registered(), None, True, base="hdfs://tmi")


def test_registered_day_is_left_alone_but_wrong_folder_stops():
    day = {"dt": "2026-12-29"}
    same = "hdfs://tmi/clean/searches/dt=2026-12-29"
    assert hive.plan(searches(), registered(), day, True, partition_location=same) == []
    with pytest.raises(hive.CatalogError, match="파티션 위치"):
        hive.plan(
            searches(),
            registered(),
            day,
            True,
            partition_location="hdfs://tmi/clean/x/dt=2026-12-29",
        )
    with pytest.raises(hive.CatalogError, match="파티션 위치"):
        hive.plan(
            searches(),
            registered(),
            day,
            True,
            partition_location="hdfs://tmi/clean/searches/dt%3D2026-12-29",
        )


def test_files_of_one_day_must_share_a_schema():
    one = [("a", "int")]
    hive.same_files_schema(one, list(one), "/clean/x/dt=2026-12-29")
    with pytest.raises(hive.CatalogError, match="파일끼리"):
        hive.same_files_schema(one, [*one, ("b", "string")], "/clean/x/dt=2026-12-29")


def test_registry_is_found_from_option_env_or_repo(tmp_path, monkeypatch):
    given = tmp_path / "given.json"
    given.write_text("{}", encoding="utf-8")
    env = tmp_path / "env.json"
    env.write_text("{}", encoding="utf-8")
    assert hive.registry_path(str(given), {hive.REGISTRY_ENV: str(env)}) == given
    assert hive.registry_path(None, {hive.REGISTRY_ENV: str(env)}) == env
    assert hive.registry_path(None, {}) == hive.REGISTRY
    monkeypatch.setattr(hive, "REGISTRY", tmp_path / "none.json")
    with pytest.raises(hive.CatalogError, match="tables.json"):
        hive.registry_path(str(tmp_path / "missing.json"), {})


def test_planned_table_is_not_registered():
    tables = {"clean.future": {"row": "아직 없음", "status": "planned"}}
    with pytest.raises(hive.CatalogError, match="만들지 않은"):
        hive.table_comment("clean.future", tables)


@pytest.mark.parametrize(
    ("result", "ok"),
    [
        (
            {
                "same_columns": True,
                "folder": 87,
                "catalog": 87,
                "only_folder": 0,
                "only_catalog": 0,
            },
            True,
        ),
        (
            {
                "same_columns": True,
                "folder": 87,
                "catalog": 87,
                "only_folder": 1,
                "only_catalog": 1,
            },
            False,
        ),
        ({"same_columns": False, "folder": 87, "catalog": 87}, False),
        (
            {
                "same_columns": True,
                "folder": 87,
                "catalog": 86,
                "only_folder": 1,
                "only_catalog": 0,
            },
            False,
        ),
    ],
)
def test_check_needs_same_columns_and_rows_not_only_counts(result, ok):
    assert hive.parity_ok(result) is ok


def test_partition_lookup_matches_exact_names_only():
    """SHOW PARTITIONS에 필터를 붙이지 않고, 돌려받은 이름을 정확히 견준다."""
    listed = ["dt=2026-12-28", "dt=2026-12-29 ", "dt=2026-12-290"]
    assert hive.has_partition(listed, {"dt": "2026-12-29"})
    assert not hive.has_partition(listed, {"dt": "2026-12-2"})
    assert not hive.has_partition(["dt=2026-12-29/event_type=a"], {"dt": "2026-12-29"})
    assert hive.has_partition(
        ["dt=2026-12-29/event_type=a"], {"dt": "2026-12-29", "event_type": "a"}
    )


# gateway의 DESCRIBE FORMATTED mart.ad_daily PARTITION (dt='2026-12-29') 결과와 같은 구조(값은 줄임)
DESCRIBED = [
    ("creative_id", "bigint"),
    ("dt", "date"),
    ("# Partition Information", ""),
    ("# col_name", "data_type"),
    ("dt", "date"),
    ("", ""),
    ("# Detailed Partition Information", ""),
    ("Database", "mart"),
    ("Table", "ad_daily"),
    ("Partition Values", "[dt=2026-12-29]"),
    ("Location", "hdfs://tmi/mart/ad_daily/dt=2026-12-29"),
    ("Serde Library", "org.apache.hadoop.hive.ql.io.parquet.serde.ParquetHiveSerDe"),
    ("", ""),
    ("# Storage Information", ""),
    ("Location", "hdfs://tmi/mart/ad_daily"),
]


def test_partition_location_reads_only_the_partition_section():
    assert hive.partition_location(DESCRIBED) == "hdfs://tmi/mart/ad_daily/dt=2026-12-29"
    # 표 Location이 파티션 구간보다 앞에 있어도 같다.
    swapped = [DESCRIBED[-2], DESCRIBED[-1], *DESCRIBED[:-2]]
    assert hive.partition_location(swapped) == "hdfs://tmi/mart/ad_daily/dt=2026-12-29"


@pytest.mark.parametrize(
    "rows",
    [
        [r for r in DESCRIBED if r[0] != "# Detailed Partition Information"],  # 구간 없음
        [r for r in DESCRIBED if r[1] != "hdfs://tmi/mart/ad_daily/dt=2026-12-29"],  # 위치 없음
        [*DESCRIBED[:11], ("Location", "hdfs://tmi/other"), *DESCRIBED[11:]],  # 구간 안에 둘
        [*DESCRIBED[:10], ("Location", ""), *DESCRIBED[11:]],  # 빈 값
    ],
)
def test_partition_location_missing_or_ambiguous_stops(rows):
    with pytest.raises(hive.CatalogError, match="파티션 위치"):
        hive.partition_location(rows)


def test_existing_partition_from_description_is_a_no_op():
    where = hive.partition_location(DESCRIBED)
    table = hive.from_schema("mart.ad_daily", [("creative_id", "bigint")], [("dt", "date")])
    old = hive.Registered(table, "EXTERNAL", "hdfs://tmi/mart/ad_daily", "false")
    assert (
        hive.plan(table, old, {"dt": "2026-12-29"}, True, "hdfs://tmi", "hdfs://tmi/mart", where)
        == []
    )


def test_non_ascii_sql_is_refused_before_it_reaches_the_metastore():
    """운영 Metastore는 latin1이라 한글 설명이 들어간 CREATE는 실패한다(hive-01, CODEX 재현)."""
    korean = searches(comment="한 행: 검색 한 번")
    with pytest.raises(hive.CatalogError, match="영문"):
        hive.plan(korean, None, {"dt": "2026-12-29"}, True)
    every = hive.registry()
    for name, entry in every.items():
        if entry.get("status") == "built":
            assert hive.table_comment(name, every).isascii(), name
