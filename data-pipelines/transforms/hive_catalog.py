"""레이크 표를 Hive Metastore에 등록한다(docs/data/metadata.md 4·5장, docs/data/hive.md).

열과 타입은 손으로 적지 않고 그날 다 쓴 폴더(_SUCCESS)의 Parquet 스키마에서 만든다(M5).
이미 등록된 표와 열이 다르면 아무것도 바꾸지 않고 멈춘다. 맨 뒤에 더한 열만 따라간다(6장).

    spark-submit hive_catalog.py plan  clean.searches 2026-12-29   # 문장만 보여 준다(기본)
    spark-submit hive_catalog.py apply clean.searches 2026-12-29   # 표와 그날 파티션을 등록
    spark-submit hive_catalog.py check clean.searches 2026-12-29   # 폴더와 표의 행 수를 견줌

이 파일의 함수는 Spark 없이 시험한다. Spark를 부르는 것은 맨 아래 main뿐이다.
HDFS 권한은 바꾸지 않는다. /raw를 등록해도 작업 계정만 읽는 것은 그대로다.
"""

from __future__ import annotations

import json
import os
import re
import sys
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit

LAYERS = ("raw", "clean", "mart", "ai")
TWO_LEVEL = {"raw.events"}
# 표 목록. Spark 배포 묶음에 contracts/가 없을 수 있어 환경 변수나 --registry로도 받는다.
REGISTRY_ENV = "TMI_LAKE_REGISTRY"
METASTORE_ENV = "HIVE_METASTORE_URI"
REGISTRY = Path(__file__).resolve().parents[2] / "contracts/lake/tables.json"
# Hive에서 따로 쓰는 낱말이라 이름으로 쓸 때 백틱이 꼭 필요한 것(M6). 모든 이름을 백틱으로 감싸므로
# 목록은 시험에서 빠뜨리지 않았는지 보는 데만 쓴다.
RESERVED = {"partition", "offset", "date", "timestamp", "user", "time", "order", "group"}
NAME = re.compile(r"[a-z][a-z0-9_]*")
# hdfs://이름 만 받는다. 서버 이름에 점이나 포트가 있거나 IP면 마스터가 바뀔 때 깨진다(M2).
NAMESERVICE = re.compile(r"hdfs://[a-z][a-z0-9-]*")
SIMPLE = {
    "boolean": "BOOLEAN",
    "tinyint": "TINYINT",
    "smallint": "SMALLINT",
    "int": "INT",
    "bigint": "BIGINT",
    "float": "FLOAT",
    "double": "DOUBLE",
    "string": "STRING",
    "binary": "BINARY",
    "date": "DATE",
    "timestamp": "TIMESTAMP",
}


class CatalogError(Exception):
    """등록하면 안 되는 상태. 데이터는 그대로 두고 작업을 실패로 남긴다."""


@dataclass(frozen=True)
class Column:
    name: str
    kind: str  # Hive 타입
    comment: str = ""


@dataclass(frozen=True)
class Table:
    name: str  # clean.searches
    columns: tuple[Column, ...]
    partitions: tuple[Column, ...]
    comment: str = ""

    @property
    def layer(self) -> str:
        return self.name.split(".")[0]

    @property
    def folder(self) -> str:
        return self.name.replace(".", "/", 1)


def split_name(table: str) -> tuple[str, str]:
    layer, _, short = table.partition(".")
    if layer not in LAYERS or not NAME.fullmatch(short or ""):
        raise CatalogError(f"{table}: raw, clean, mart, ai 가운데 하나의 표 이름이 아닙니다")
    return layer, short


def quote(name: str) -> str:
    if not NAME.fullmatch(name):
        raise CatalogError(f"{name}: 소문자 snake_case 이름만 씁니다")
    return f"`{name}`"


def text(value: str) -> str:
    """작은따옴표 문자열. ANSI_QUOTES를 켠 Metastore에서도 같은 뜻이다."""
    return "'" + value.replace("\\", "\\\\").replace("'", "\\'") + "'"


def _split_top(body: str) -> list[str]:
    """괄호·꺾쇠 안의 쉼표는 두고 맨 바깥 쉼표에서만 나눈다."""
    parts, depth, start = [], 0, 0
    for i, ch in enumerate(body):
        if ch in "<(":
            depth += 1
        elif ch in ">)":
            depth -= 1
        elif ch == "," and depth == 0:
            parts.append(body[start:i])
            start = i + 1
    parts.append(body[start:])
    return [p.strip() for p in parts if p.strip()]


def hive_type(spark: str) -> str:
    """Spark의 simpleString 타입을 Hive 타입으로. 모르는 타입은 멈춘다."""
    kind = spark.strip().lower()
    if kind in SIMPLE:
        return SIMPLE[kind]
    if m := re.fullmatch(r"decimal\((\d+),\s*(\d+)\)", kind):
        return f"DECIMAL({m[1]},{m[2]})"
    if kind.startswith("array<") and kind.endswith(">"):
        return f"ARRAY<{hive_type(kind[6:-1])}>"
    if kind.startswith("map<") and kind.endswith(">"):
        key, value = _split_top(kind[4:-1])
        return f"MAP<{hive_type(key)},{hive_type(value)}>"
    if kind.startswith("struct<") and kind.endswith(">"):
        fields = []
        for field in _split_top(kind[7:-1]):
            name, _, inner = field.partition(":")
            fields.append(f"{quote(name.strip())}:{hive_type(inner)}")
        return f"STRUCT<{','.join(fields)}>"
    # timestamp_ntz는 Hive 3.1.3에 없고, void는 값이 모두 비어 타입을 모르는 열이다.
    raise CatalogError(f"Hive에 등록할 수 없는 타입입니다: {spark}")


def from_schema(
    table: str,
    fields: Iterable[tuple[str, str]],
    partitions: Iterable[tuple[str, str]],
    comment: str = "",
    comments: dict[str, str] | None = None,
) -> Table:
    """(이름, Spark 타입) 목록으로 표를 만든다. 파티션 열은 본문 열에서 뺀다."""
    split_name(table)
    comments = comments or {}
    parts = tuple(Column(n, hive_type(k), comments.get(n, "")) for n, k in partitions)
    keys = {p.name for p in parts}
    cols = tuple(Column(n, hive_type(k), comments.get(n, "")) for n, k in fields if n not in keys)
    if not cols:
        raise CatalogError(f"{table}: 열이 없습니다")
    for col in (*cols, *parts):
        quote(col.name)
    if len({c.name for c in cols}) != len(cols):
        raise CatalogError(f"{table}: 이름이 같은 열이 있습니다")
    return Table(table, cols, parts, comment)


def location(base: str, folder: str) -> str:
    """base가 비면 /clean/searches처럼 경로만, 있으면 hdfs://이름/clean/searches."""
    if base and not NAMESERVICE.fullmatch(base):
        raise CatalogError(f"{base}: hdfs://이름 형태의 논리 nameservice만 씁니다(IP·포트 금지)")
    return f"{base}/{folder}"


def _columns(cols: Iterable[Column]) -> str:
    lines = []
    for c in cols:
        line = f"    {quote(c.name)} {c.kind}"
        if c.comment:
            line += f" COMMENT {text(c.comment)}"
        lines.append(line)
    return ",\n".join(lines)


def create_sql(table: Table, base: str = "") -> str:
    """M1~M4: EXTERNAL, purge 끔, 위치에 서버 이름 없음, 날짜 파티션."""
    layer, short = split_name(table.name)
    sql = f"CREATE EXTERNAL TABLE IF NOT EXISTS {quote(layer)}.{quote(short)} (\n"
    sql += _columns(table.columns) + "\n)"
    if table.comment:
        sql += f"\nCOMMENT {text(table.comment)}"
    if table.partitions:
        sql += "\nPARTITIONED BY (\n" + _columns(table.partitions) + "\n)"
    sql += "\nSTORED AS PARQUET"
    sql += f"\nLOCATION {text(location(base, table.folder))}"
    props = {"external.table.purge": "false", "tmi.layer": layer}
    sql += "\nTBLPROPERTIES (" + ", ".join(f"{text(k)}={text(v)}" for k, v in props.items()) + ")"
    return sql


def partition_spec(values: dict[str, str]) -> tuple[str, str]:
    """(PARTITION 절, 하위 폴더). 폴더의 '='는 그대로 둔다. %3D로 바꾸면 Hive가 0행을 읽는다."""
    clauses, folders = [], []
    for name, value in values.items():
        if "/" in value or "=" in value or not value:
            raise CatalogError(f"{name}={value}: 파티션 값에 / 나 = 를 쓸 수 없습니다")
        clauses.append(f"{quote(name)}={text(value)}")
        folders.append(f"{name}={value}")
    return ", ".join(clauses), "/".join(folders)


def add_partition_sql(table: Table, values: dict[str, str], base: str = "") -> str:
    """같은 날을 다시 등록해도 그대로다(IF NOT EXISTS)."""
    layer, short = split_name(table.name)
    if [p.name for p in table.partitions] != list(values):
        want = ", ".join(p.name for p in table.partitions) or "없음"
        raise CatalogError(f"{table.name}: 파티션 열은 {want} 순서입니다")
    spec, folder = partition_spec(values)
    where = location(base, f"{table.folder}/{folder}")
    return (
        f"ALTER TABLE {quote(layer)}.{quote(short)} ADD IF NOT EXISTS "
        f"PARTITION ({spec}) LOCATION {text(where)}"
    )


def drift(registered: Table, found: Table) -> list[Column]:
    """맨 뒤에 더한 열만 돌려준다. 그 밖의 차이는 CatalogError로 멈춘다(fail-closed)."""
    problems = []
    if [(p.name, p.kind) for p in registered.partitions] != [
        (p.name, p.kind) for p in found.partitions
    ]:
        problems.append("파티션 열이 다릅니다")
    old, new = registered.columns, found.columns
    for i, col in enumerate(old):
        if i >= len(new):
            problems.append(f"{col.name}: 폴더에 없는 열입니다")
        elif new[i].name != col.name:
            problems.append(f"{i + 1}번째 열이 {col.name}에서 {new[i].name}(으)로 바뀌었습니다")
        elif new[i].kind != col.kind:
            problems.append(f"{col.name}: 타입이 {col.kind}에서 {new[i].kind}(으)로 바뀌었습니다")
    if problems:
        raise CatalogError(f"{registered.name}: " + "; ".join(problems))
    return list(new[len(old) :])


def add_columns_sql(table: Table, added: list[Column]) -> str:
    layer, short = split_name(table.name)
    return f"ALTER TABLE {quote(layer)}.{quote(short)} ADD COLUMNS (\n" + _columns(added) + "\n)"


def create_database_sql(layer: str, base: str = "") -> str:
    """raw, clean, mart, ai 데이터베이스. 위치는 그 단계의 폴더다."""
    if layer not in LAYERS:
        raise CatalogError(f"{layer}: raw, clean, mart, ai 가운데 하나입니다")
    return f"CREATE DATABASE IF NOT EXISTS {quote(layer)} LOCATION {text(location(base, layer))}"


def same_location(found: str, expected: str) -> bool:
    """경로가 같고, 기대한 쪽에 nameservice가 있으면 그것도 같아야 한다. 끝의 /는 무시한다."""
    a, b = urlsplit(found or ""), urlsplit(expected)
    if a.path.rstrip("/") != b.path.rstrip("/"):
        return False
    if b.scheme and (a.scheme, a.netloc) != (b.scheme, b.netloc):
        return False
    return a.scheme in ("", "hdfs")


@dataclass(frozen=True)
class Registered:
    """Metastore에 이미 있는 것. kind는 EXTERNAL_TABLE 등, purge는 external.table.purge 값."""

    table: Table
    kind: str
    location: str
    purge: str | None = None


def verify_database(layer: str, found_location: str | None, base: str = "") -> None:
    if found_location is not None and not same_location(found_location, location(base, layer)):
        raise CatalogError(
            f"{layer}: 데이터베이스 위치가 {found_location}입니다({location(base, layer)}가 아님)"
        )


def verify_registered(old: Registered, base: str = "") -> None:
    """관리형 표, 다른 폴더, purge가 켜진 표에는 더 등록하지 않는다(fail-closed)."""
    want = location(base, old.table.folder)
    problems = []
    if old.kind.upper() not in ("EXTERNAL", "EXTERNAL_TABLE"):
        problems.append(f"EXTERNAL이 아닙니다({old.kind})")
    if not same_location(old.location, want):
        problems.append(f"위치가 {old.location}입니다({want}가 아님)")
    if (old.purge or "false").lower() != "false":
        problems.append("external.table.purge가 켜져 있습니다")
    if problems:
        raise CatalogError(f"{old.table.name}: " + "; ".join(problems))


def verify_partition(
    table: Table, values: dict[str, str], found_location: str | None, base: str = ""
) -> bool:
    """이미 등록된 날이면 True. 등록됐는데 다른 폴더를 가리키면 멈춘다."""
    if found_location is None:
        return False
    _, folder = partition_spec(values)
    want = location(base, f"{table.folder}/{folder}")
    if not same_location(found_location, want):
        raise CatalogError(
            f"{table.name} {values}: 파티션 위치가 {found_location}입니다({want}가 아님)"
        )
    return True


def has_partition(listed: Iterable[str], values: dict[str, str]) -> bool:
    """SHOW PARTITIONS가 돌려준 이름(dt=2026-12-29, a=1/b=2)에 정확히 같은 것이 있는가."""
    _, folder = partition_spec(values)
    return folder in {item.strip() for item in listed}


PARTITION_SECTION = "# Detailed Partition Information"


def partition_location(rows: Iterable[tuple[str | None, str | None]]) -> str:
    """DESCRIBE FORMATTED ... PARTITION 결과에서 파티션 구간의 Location 하나.

    같은 결과에 표의 Location도 있어 이름만으로 고르면 표 폴더를 읽는다(gateway 실측).
    구간이 없거나 그 안의 Location이 하나가 아니면 멈춘다.
    """
    inside, found, seen = False, [], False
    for name, value in rows:
        name = (name or "").strip()
        if name.startswith("#"):
            inside = name == PARTITION_SECTION
            seen = seen or inside
            continue
        if inside and name == "Location":
            found.append((value or "").strip())
    if not seen or len(found) != 1 or not found[0]:
        raise CatalogError(
            f"파티션 위치를 하나로 읽지 못했습니다(구간 {seen}, Location {len(found)}개)"
        )
    return found[0]


def same_files_schema(
    one: list[tuple[str, str]], merged: list[tuple[str, str]], where: str
) -> None:
    """한 날짜의 파일끼리 스키마가 다르면 mergeSchema 결과가 달라진다. 그러면 멈춘다."""
    if one != merged:
        raise CatalogError(f"{where}: 같은 날 파일끼리 스키마가 다릅니다")


def plan(
    found: Table,
    registered: Registered | Table | None,
    day_values: dict[str, str] | None,
    done: bool,
    base: str = "",
    database: str | None | bool = True,
    partition_location: str | None = None,
) -> list[str]:
    """실행할 문장 목록. 그날 폴더에 _SUCCESS가 없으면(done=False) 아무것도 하지 않고 멈춘다.

    database는 데이터베이스의 위치(있을 때), 없으면 None. True는 확인하지 않은 것으로 본다.
    """
    if day_values is not None and not done:
        raise CatalogError(f"{found.name} {day_values}: 다 쓰지 않은 폴더(_SUCCESS 없음)입니다")
    steps = []
    if database is None:
        steps.append(create_database_sql(found.layer, base))
    elif isinstance(database, str):
        verify_database(found.layer, database, base)
    if isinstance(registered, Registered):
        verify_registered(registered, base)
        registered = registered.table
    if registered is None:
        steps.append(create_sql(found, base))
    elif added := drift(registered, found):
        steps.append(add_columns_sql(registered, added))
    if day_values is not None and not verify_partition(found, day_values, partition_location, base):
        steps.append(add_partition_sql(found, day_values, base))
    for sql in steps:
        if not sql.isascii():
            # latin1 Metastore에 넣으면 실패하거나 글자가 깨진다. 실행하기 전에 멈춘다.
            raise CatalogError(f"{found.name}: 영문이 아닌 글자가 있는 문장은 실행하지 않습니다")
    return steps


def day_partitions(day: date, extra: dict[str, str] | None = None) -> dict[str, str]:
    """dt 하나, raw.events처럼 두 단계면 extra로 나머지를 받는다(M4)."""
    return {"dt": day.isoformat()} | (extra or {})


def registry_path(given: str | None = None, env: dict[str, str] | None = None) -> Path:
    """--registry, 환경 변수, 저장소의 contracts 순서로 찾는다. 없으면 등록하지 않고 멈춘다."""
    env = os.environ if env is None else env
    for candidate in (given, env.get(REGISTRY_ENV), str(REGISTRY)):
        if candidate and Path(candidate).is_file():
            return Path(candidate)
    raise CatalogError(
        f"표 목록(tables.json)을 찾지 못했습니다. --registry나 {REGISTRY_ENV}로 정본 경로를 주세요"
    )


def registry(path: Path | None = None) -> dict[str, dict]:
    return json.loads((path or registry_path()).read_text(encoding="utf-8"))


def table_comment(table: str, tables: dict[str, dict] | None = None) -> str:
    """표 설명. 목록에 없거나 만들지 않은 표는 등록하지 않는다.

    운영 Metastore의 TABLE_PARAMS·COLUMNS_V2가 latin1이라 한글을 넣으면 CREATE가 실패한다
    (hive-01 격리 시험, 2026-12-30). 그래서 설명은 영문으로 두고,
    한 행의 뜻(한글)은 표 목록에서 본다.
    """
    tables = registry() if tables is None else tables
    entry = tables.get(table)
    if entry is None:
        raise CatalogError(f"{table}: contracts/lake/tables.json에 없는 표입니다")
    if entry.get("status") == "retiring":
        raise CatalogError(f"{table}: 없애는 중인 표라 등록하지 않습니다({entry.get('use')})")
    if entry.get("status") != "built":
        raise CatalogError(f"{table}: 아직 만들지 않은 표(status={entry.get('status')})입니다")
    if not entry.get("row"):
        raise CatalogError(f"{table}: 표 목록에 한 행의 뜻이 없습니다")
    return f"TMI lake table {table}. Row meaning: contracts/lake/tables.json"


# ---- Spark (운영에서만) ----


def _described(spark, sql: str) -> dict[str, str]:
    """DESCRIBE ... EXTENDED/FORMATTED의 (이름, 값) 줄."""
    return {(r[0] or "").strip(): (r[1] or "").strip() for r in spark.sql(sql).collect()}


def _database(spark, layer: str) -> str | None:
    if not spark.catalog.databaseExists(layer):
        return None
    info = _described(spark, f"DESCRIBE DATABASE {quote(layer)}")
    return info.get("Location") or info.get("Database Location") or ""


def _registered(spark, table: str) -> Registered | None:
    layer, short = split_name(table)
    if not spark.catalog.tableExists(short, layer):
        return None
    cols = spark.catalog.listColumns(short, layer)
    body = [(c.name, c.dataType) for c in cols if not c.isPartition]
    parts = [(c.name, c.dataType) for c in cols if c.isPartition]
    info = _described(spark, f"DESCRIBE TABLE EXTENDED {quote(layer)}.{quote(short)}")
    props = info.get("Table Properties", "")
    purge = re.search(r"external\.table\.purge=(\w+)", props)
    return Registered(
        from_schema(table, body, parts),
        info.get("Type", ""),
        info.get("Location", ""),
        purge[1] if purge else None,
    )


def _partition(spark, table: str, values: dict[str, str]) -> str | None:
    """SHOW PARTITIONS에 PARTITION 필터를 붙이면 Hive 3.1.3 + MariaDB에서 MetaException이 난다.
    그래서 필터 없이 목록을 받아 정확히 같은 이름이 있을 때만 위치를 묻는다(hive-01, 2026-12-30).
    """
    layer, short = split_name(table)
    name = f"{quote(layer)}.{quote(short)}"
    listed = [r[0] for r in spark.sql(f"SHOW PARTITIONS {name}").collect()]
    if not has_partition(listed, values):
        return None
    spec, _ = partition_spec(values)
    rows = spark.sql(f"DESCRIBE FORMATTED {name} PARTITION ({spec})").collect()
    return partition_location([(r[0], r[1]) for r in rows])


def _found(spark, table: str, folder: str, partitions: list[str], tables: dict) -> Table:
    one = spark.read.parquet(folder).schema
    merged = spark.read.option("mergeSchema", "true").parquet(folder).schema
    pairs = [(f.name, f.dataType.simpleString()) for f in one.fields]
    same_files_schema(pairs, [(f.name, f.dataType.simpleString()) for f in merged.fields], folder)
    parts = [(p, "date" if p == "dt" else "string") for p in partitions]
    return from_schema(table, pairs, parts, table_comment(table, tables))


def _parity(spark, table: str, folder: str, day: date) -> dict:
    """폴더와 표가 열·행 모두 같은지. 한쪽에만 있는 행 수를 센다."""
    layer, short = split_name(table)
    direct = spark.read.parquet(folder)
    listed = spark.table(f"{layer}.{short}").where(f"dt = DATE {text(str(day))}").drop("dt")
    same_columns = [(f.name, f.dataType) for f in direct.schema.fields if f.name != "dt"] == [
        (f.name, f.dataType) for f in listed.schema.fields
    ]
    result = {"folder": direct.count(), "catalog": listed.count(), "same_columns": same_columns}
    if same_columns:
        cols = [c for c in direct.columns if c != "dt"]
        result["only_folder"] = direct.select(cols).exceptAll(listed.select(cols)).count()
        result["only_catalog"] = listed.select(cols).exceptAll(direct.select(cols)).count()
    return result


def parity_ok(result: dict) -> bool:
    return (
        result.get("same_columns") is True
        and result.get("folder") == result.get("catalog")
        and result.get("only_folder") == 0
        and result.get("only_catalog") == 0
    )


def day_folder(base: str, table: str, day: date) -> str:
    layer, short = split_name(table)
    return f"{location(base, f'{layer}/{short}')}/dt={day}"


def ready(spark, folder: str) -> bool:
    """그날 폴더에 _SUCCESS가 있는지. 날짜 폴더가 없는 표(차원 표)도 False다."""
    jvm = spark._jvm.org.apache.hadoop.fs
    path = jvm.Path(folder + "/_SUCCESS")
    return bool(path.getFileSystem(spark._jsc.hadoopConfiguration()).exists(path))


def register_day(
    spark,
    table: str,
    day: date,
    base: str,
    tables: dict,
    *,
    apply: bool,
    runner: Callable[[str], None] | None = None,
) -> list[str]:
    """하루 폴더를 등록하는 문장. apply면 실행까지 한다. 폴더 준비 확인은 부르는 쪽이 한다."""
    if table in TWO_LEVEL:
        raise CatalogError(f"{table}: 두 단계 파티션 표는 아직 등록하지 않습니다")
    table_comment(table, tables)
    layer, _ = split_name(table)
    folder = day_folder(base, table, day)
    values = day_partitions(day)
    found = _found(spark, table, folder, ["dt"], tables)
    registered = _registered(spark, table)
    where = _partition(spark, table, values) if registered else None
    steps = plan(found, registered, values, True, base, _database(spark, layer), where)
    if apply:
        run = runner or spark.sql
        for sql in steps:
            run(sql)
    return steps


def session(name: str):
    """Metastore 주소가 없으면 멈춘다. 그대로 두면 임시 Metastore에 등록하고 성공으로 끝난다."""
    from pyspark.sql import SparkSession  # 운영 gateway에서만 있음

    builder = SparkSession.builder.appName(name).enableHiveSupport()
    if uri := os.environ.get(METASTORE_ENV):
        builder = builder.config("spark.hadoop.hive.metastore.uris", uri)
    spark = builder.getOrCreate()
    if not spark.sparkContext._jsc.hadoopConfiguration().get("hive.metastore.uris"):
        spark.stop()
        raise CatalogError(
            f"Metastore 주소가 없습니다. {METASTORE_ENV}=thrift://<주소>:9083을 주세요"
        )
    spark.conf.set("spark.sql.session.timeZone", "UTC")  # M7
    return spark


def main(argv: list[str], runner: Callable[[str], None] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(description="레이크 표를 Hive Metastore에 등록")
    parser.add_argument("mode", choices=["plan", "apply", "check"])
    parser.add_argument("table")
    parser.add_argument("day", type=date.fromisoformat)
    parser.add_argument("base", nargs="?", default="", help="hdfs://이름 (없으면 경로만)")
    parser.add_argument("--registry", help=f"tables.json 경로(없으면 {REGISTRY_ENV}, 저장소 순)")
    args = parser.parse_args(argv)
    table, day, base = args.table, args.day, args.base
    if table in TWO_LEVEL:
        # 폴더가 dt/event_type 두 단계라 event_type마다 등록해야 한다(5장). 아직 만들지 않았다.
        raise CatalogError(f"{table}: 두 단계 파티션 표는 아직 등록하지 않습니다")
    tables = registry(registry_path(args.registry))
    table_comment(table, tables)  # 목록에 없거나 만들지 않은 표는 Spark를 켜기 전에 멈춘다

    spark = session("tmi-hive-catalog")
    folder = day_folder(base, table, day)
    if not ready(spark, folder):
        raise CatalogError(f"{folder}: _SUCCESS가 없어 등록하지 않습니다")
    if args.mode == "check":
        result = {"table": table, "dt": str(day)} | _parity(spark, table, folder, day)
        print(json.dumps(result))
        return 0 if parity_ok(result) else 1
    steps = register_day(spark, table, day, base, tables, apply=args.mode == "apply", runner=runner)
    if args.mode == "plan":
        print(";\n\n".join(steps) + (";" if steps else "-- 바꿀 것 없음"))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
