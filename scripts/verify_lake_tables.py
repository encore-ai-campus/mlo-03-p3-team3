"""데이터 레이크의 표가 겹치지 않는지 검사하고, 이미 있는 표를 찾는다(Python 3.12+).

    python scripts/verify_lake_tables.py               # 검사
    python scripts/verify_lake_tables.py --find posts  # posts가 있는 표와 데이터 사전의 열

규칙은 docs/data/table-rules.md, 표 목록은 contracts/lake/tables.json에 있다.
"""

import ast
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REGISTRY = ROOT / "contracts/lake/tables.json"
CODE = ROOT / "data-pipelines/transforms"
DICTIONARY = ROOT / "docs/data/gold-dictionary.md"
SCHEMA = ROOT / "database/schema/install.sql"

NAME = re.compile(r"(raw|clean|mart|ai)\.[a-z][a-z0-9_]*")
PATH = re.compile(r"(raw|clean|mart|ai)/([a-z][a-z0-9_]*)(?:/.*)?")
STATUSES = ("planned", "built", "retiring")
FIELDS = {"row", "job", "status", "key", "source", "use", "request"}
# 배치가 불러 쓰는 부품. 여기서 쓴 표는 그 배치가 만든 것이다.
PARTS = {"lake": "lake_daily", "mart": "lake_daily", "quality": "lake_daily"}
LAYERS = {"RAW_ROOT": "raw", "CLEAN": "clean", "MART": "mart", "AI": "ai"}


def once(pairs: list) -> dict:
    """같은 이름이 두 번 있으면 json은 앞의 것을 조용히 버린다. 그래서 직접 막는다."""
    found = {}
    for name, value in pairs:
        if name in found:
            raise ValueError(f"{name}: 목록에 두 번 적혀 있습니다")
        found[name] = value
    return found


def load(path: Path = REGISTRY) -> dict[str, dict]:
    return json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=once)


def db_tables(sql: str) -> set[str]:
    found, schema = set(), ""
    for use, table in re.findall(r"^USE `?(\w+)`?;|^CREATE TABLE `?(\w+)`?", sql, re.MULTILINE):
        schema = use or schema
        if table:
            found.add(f"{schema}.{table}")
    return found


def check_registry(tables: dict[str, dict], db: set[str]) -> list[str]:
    errors, copies, rows = [], {}, {}
    for name, table in tables.items():
        layer, _, short = name.partition(".")
        status, source, use = table.get("status"), table.get("source"), table.get("use")
        if not NAME.fullmatch(name):
            errors.append(f"{name}: 이름은 raw, clean, mart, ai 뒤에 소문자 snake_case입니다")
        if unknown := set(table) - FIELDS:
            errors.append(f"{name}: 모르는 항목 {sorted(unknown)}")
        if not table.get("row") or status not in STATUSES:
            errors.append(f"{name}: row와 status({', '.join(STATUSES)})를 적으세요")
        if status != "planned" and not table.get("job"):
            errors.append(f"{name}: 만드는 작업(job)을 적으세요")
        if (status == "retiring") != bool(use):
            errors.append(f"{name}: 없앨 표(retiring)에만 대신 쓸 표(use)를 적습니다")
        if use and tables.get(use, {}).get("status") not in ("planned", "built"):
            errors.append(f"{name}: 대신 쓸 표 {use}가 목록에 없거나 없앨 표입니다")
        if source and source not in (db if layer == "raw" else tables):
            errors.append(f"{name}: 원천 {source}를 찾을 수 없습니다")
        if status == "retiring":
            continue
        if layer == "raw" and short != "events":
            if not source or not short.startswith("db_"):
                errors.append(f"{name}: DB 사본은 이름을 db_로 시작하고 source를 적습니다")
            elif (first := copies.setdefault(source, name)) != name:
                errors.append(f"{name}: 원천 {source}의 사본이 이미 있습니다. {first}를 쓰세요")
        # 기간으로 묶은 표만 본다. 노출 번호처럼 이름이 같아도 다른 번호일 수 있다.
        if layer == "mart" and "dt" in table.get("key", []):
            key = tuple(sorted(table["key"]))
            if (first := rows.setdefault(key, name)) != name:
                errors.append(
                    f"{name}: 한 행의 기준 {list(key)}이 {first}와 같습니다. 열을 더하세요"
                )
    return errors


def text_of(node: ast.AST, names: dict[str, str]) -> str | None:
    """문자열, 이름을 붙인 문자열, 둘을 이은 f-string만 읽는다. 나머지는 None이다."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.Name):
        return names.get(node.id)
    if isinstance(node, ast.JoinedStr):
        parts = [
            text_of(part.value if isinstance(part, ast.FormattedValue) else part, names)
            for part in node.values
        ]
        return None if None in parts else "".join(parts)
    return None


def used(source: str) -> tuple[set[str], set[str]]:
    """코드에 나온 표와, 그 가운데 .write(표, …)로 쓰는 표."""
    tree, names = ast.parse(source), dict(LAYERS)
    for node in tree.body:
        if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name):
            value = text_of(node.value, names)
            if value is not None:
                names[node.targets[0].id] = value
    seen, written = set(), set()
    for node in ast.walk(tree):
        found = PATH.fullmatch(text_of(node, names) or "")
        if found and isinstance(node, (ast.Constant, ast.Name, ast.JoinedStr)):
            seen.add(f"{found[1]}.{found[2]}")
        if isinstance(node, ast.Dict):  # 사본 목록처럼 이름을 키로 둔 것
            keys = [text_of(key, names) or "" for key in node.keys if key]
            copies = {f"raw.{key}" for key in keys if re.fullmatch(r"db_[a-z0-9_]+", key)}
            seen |= copies
            written |= copies
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "write"
        ):
            for arg in node.args:
                if found := PATH.fullmatch(text_of(arg, names) or ""):
                    written.add(f"{found[1]}.{found[2]}")
    return seen, written


def lake_tables(source: str) -> set[str]:
    """lake.py의 TABLES에 있는 이름. lake_daily가 모두 clean에 쓴다."""
    for node in ast.parse(source).body:
        target = getattr(node, "target", None)
        if (
            isinstance(target, ast.Name)
            and target.id == "TABLES"
            and isinstance(node.value, ast.Dict)
        ):
            return {f"clean.{key.value}" for key in node.value.keys}
    raise ValueError("lake.py에서 TABLES를 찾지 못했습니다")


def check_code(tables: dict[str, dict], files: dict[str, str]) -> list[str]:
    errors = []
    for file, source in files.items():
        job = PARTS.get(file, file)
        seen, written = used(source)
        if file == "lake":
            written |= lake_tables(source)
        for name in sorted(seen | written):
            if name not in tables:
                errors.append(f"{name}: {file}.py에 있지만 표 목록에 없습니다")
        for name in sorted(written & tables.keys()):
            table = tables[name]
            if table["job"] != job:
                errors.append(
                    f"{name}: 만드는 작업은 {table['job']}입니다. {file}.py는 읽기만 하세요"
                )
            if table["status"] == "planned":
                errors.append(f"{name}: 코드가 생겼으니 status를 built로 바꾸세요")
    return errors


def check_dictionary(tables: dict[str, dict], text: str) -> list[str]:
    listed = set(re.findall(r"`((?:mart|ai)\.[a-z0-9_]+)`", text))
    errors = [f"{name}: 데이터 사전에만 있습니다" for name in sorted(listed - tables.keys())]
    for name, table in tables.items():
        if (
            name.startswith(("mart.", "ai."))
            and table["status"] != "planned"
            and name not in listed
        ):
            errors.append(f"{name}: 데이터 사전(gold-dictionary.md)에 없습니다")
    return errors


def columns(text: str) -> list[tuple[str, str, str, str]]:
    """데이터 사전의 열: (표, 열, 타입, 뜻). 표 제목이 없는 곳은 공통 열이다."""
    found, table = [], ""
    for line in text.splitlines():
        if line.startswith("#"):
            title = re.search(r"`((?:mart|ai)\.[a-z0-9_]+)`", line)
            table = title[1] if title else "공통 열"
        cells = [cell.strip() for cell in line.strip("|").split("|")]
        if len(cells) != 3 or not re.match(r"[A-Z]{3,}", cells[1]):
            continue
        names = re.findall(r"`([a-z_0-9]+)`", cells[0])
        kinds = re.split(r",\s*(?![^(]*\))", cells[1])
        kinds = kinds if len(kinds) == len(names) else kinds[:1] * len(names)
        found += [(table, *pair, cells[2]) for pair in zip(names, kinds, strict=True)]
    return found


def check_columns(text: str) -> list[str]:
    """같은 이름의 열은 어느 표에서나 타입이 같아야 한다."""
    first, errors = {}, []
    for table, name, kind, _ in columns(text):
        where, known = first.setdefault(name, (table, kind))
        if known != kind:
            errors.append(f"{table}.{name}: 타입이 {kind}인데 {where}에서는 {known}입니다")
    return errors


def validate() -> list[str]:
    tables = load()
    files = {path.stem: path.read_text(encoding="utf-8") for path in sorted(CODE.glob("*.py"))}
    dictionary = DICTIONARY.read_text(encoding="utf-8")
    return [
        *check_registry(tables, db_tables(SCHEMA.read_text(encoding="utf-8"))),
        *check_code(tables, files),
        *check_dictionary(tables, dictionary),
        *check_columns(dictionary),
    ]


def find(word: str) -> list[str]:
    word, lines = word.lower(), []
    for name, table in load().items():
        if word in f"{name} {table['row']} {table.get('source', '')}".lower():
            note = f", 대신 {table['use']}" if "use" in table else ""
            lines.append(f"{name}  {table['row']}  [{table['status']}, {table['job']}{note}]")
    for name in sorted(db_tables(SCHEMA.read_text(encoding="utf-8"))):
        if word in name:
            lines.append(f"{name}  [MariaDB]")
    for table, name, kind, meaning in columns(DICTIONARY.read_text(encoding="utf-8")):
        if word in f"{name} {meaning}".lower():
            lines.append(f"{table}.{name}  {kind}  {meaning}  [데이터 사전의 열]")
    return lines


def main() -> int:
    if len(sys.argv) == 3 and sys.argv[1] == "--find":
        print(
            "\n".join(find(sys.argv[2]))
            or "없습니다. docs/data/table-rules.md의 순서로 새로 만드세요."
        )
        return 0
    if errors := validate():
        print("\n".join(["FAIL: 표 규칙(docs/data/table-rules.md)", *errors]))
        return 1
    print(f"PASS: 표 {len(load())}개의 이름, 원천, 만드는 작업, 데이터 사전")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
