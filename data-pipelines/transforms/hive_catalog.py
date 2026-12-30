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
import re
import sys
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import date
from pathlib import Path

LAYERS = ("raw", "clean", "mart", "ai")
TWO_LEVEL = {"raw.events"}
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


def plan(
    found: Table,
    registered: Table | None,
    day_values: dict[str, str] | None,
    done: bool,
    base: str = "",
) -> list[str]:
    """실행할 문장 목록. 그날 폴더에 _SUCCESS가 없으면(done=False) 파티션은 등록하지 않는다."""
    steps = []
    if registered is None:
        steps.append(create_sql(found, base))
    elif added := drift(registered, found):
        steps.append(add_columns_sql(registered, added))
    if day_values is not None:
        if not done:
            raise CatalogError(f"{found.name} {day_values}: 다 쓰지 않은 폴더(_SUCCESS 없음)입니다")
        steps.append(add_partition_sql(found, day_values, base))
    return steps


def day_partitions(day: date, extra: dict[str, str] | None = None) -> dict[str, str]:
    """dt 하나, raw.events처럼 두 단계면 extra로 나머지를 받는다(M4)."""
    return {"dt": day.isoformat()} | (extra or {})


def registry(path: Path = REGISTRY) -> dict[str, dict]:
    return json.loads(path.read_text(encoding="utf-8"))


def table_comment(table: str, tables: dict[str, dict] | None = None) -> str:
    """표 설명은 표 목록의 '한 행'을 쓴다(M3). 목록에 없는 표는 등록하지 않는다."""
    tables = registry() if tables is None else tables
    entry = tables.get(table)
    if entry is None:
        raise CatalogError(f"{table}: contracts/lake/tables.json에 없는 표입니다")
    if entry.get("status") == "retiring":
        raise CatalogError(f"{table}: 없애는 중인 표라 등록하지 않습니다({entry.get('use')})")
    return f"한 행: {entry['row']}"


# ---- Spark (운영에서만) ----


def _registered(spark, table: str) -> Table | None:
    layer, short = split_name(table)
    if not spark.catalog.tableExists(short, layer):
        return None
    cols = spark.catalog.listColumns(short, layer)
    body = [(c.name, c.dataType) for c in cols if not c.isPartition]
    parts = [(c.name, c.dataType) for c in cols if c.isPartition]
    return from_schema(table, body, parts)


def _found(spark, table: str, folder: str, partitions: list[str]) -> Table:
    schema = spark.read.parquet(folder).schema
    fields = [(f.name, f.dataType.simpleString()) for f in schema.fields]
    parts = [(p, "date" if p == "dt" else "string") for p in partitions]
    return from_schema(table, fields, parts, table_comment(table))


def main(argv: list[str], runner: Callable[[str], None] | None = None) -> int:
    from pyspark.sql import SparkSession  # 운영 gateway에서만 있음

    mode, table, day = argv[0], argv[1], date.fromisoformat(argv[2])
    base = argv[3] if len(argv) > 3 else ""
    if table in TWO_LEVEL:
        # 폴더가 dt/event_type 두 단계라 event_type마다 등록해야 한다(5장). 아직 만들지 않았다.
        raise CatalogError(f"{table}: 두 단계 파티션 표는 아직 등록하지 않습니다")
    spark = SparkSession.builder.enableHiveSupport().getOrCreate()
    spark.conf.set("spark.sql.session.timeZone", "UTC")  # M7
    layer, short = split_name(table)
    root = location(base, f"{layer}/{short}")
    folder = f"{root}/dt={day}"
    jvm = spark._jvm.org.apache.hadoop.fs
    path = jvm.Path(folder + "/_SUCCESS")
    done = path.getFileSystem(spark._jsc.hadoopConfiguration()).exists(path)
    if not done:
        raise CatalogError(f"{folder}: _SUCCESS가 없어 등록하지 않습니다")
    found = _found(spark, table, folder, ["dt"])
    registered = _registered(spark, table)
    steps = plan(found, registered, day_partitions(day), done, base)
    if mode == "plan":
        print(";\n\n".join(steps) + ";")
        return 0
    if mode == "apply":
        run = runner or spark.sql
        for sql in steps:
            run(sql)
        return 0
    if mode == "check":
        direct = spark.read.parquet(folder).count()
        listed = spark.sql(
            f"SELECT COUNT(*) FROM {quote(layer)}.{quote(short)} WHERE `dt` = DATE {text(str(day))}"
        ).first()[0]
        print(json.dumps({"table": table, "dt": str(day), "folder": direct, "catalog": listed}))
        return 0 if direct == listed else 1
    raise CatalogError(f"{mode}: plan, apply, check 가운데 하나입니다")


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
