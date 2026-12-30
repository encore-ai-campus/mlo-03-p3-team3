"""PR에서 바뀐 파일로 CI가 검사할 범위를 고른다. 애매하면 전부 검사한다.

    python scripts/affected.py backend origin/develop    # 돌릴 시험 파일. 전부면 all
    python scripts/affected.py frontend origin/develop   # 검사할 화면
    python scripts/affected.py spark origin/develop      # Spark 시험을 나눈 묶음. 없으면 []

바뀐 파일을 부르는 코드로 넓혀 가며 백엔드 시험을 고른다. 따로 관리하는 목록은 없다.
서비스, 계약, DB, 공용 시험 도구가 바뀌면 전부 돌린다.
develop 푸시도 항상 전부 돌려, 여기서 놓친 것이 있으면 병합 직후에 드러난다.
Spark 시험은 오래 걸려 배치 코드, 그 시험, 레이크 표 목록이 바뀐 PR에서만 관련된 것을 돌린다.
"""

import json
import re
import subprocess
import sys
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[1]
TESTS = "tests/backend/tests/"
SERVICES = ("sns", "admin", "advertiser")
CHECKS = ("scripts/verify.py", "scripts/affected.py")
# 바뀌면 관련 시험만 돌리는 폴더. 여기 없는 곳이 바뀌면 전부 돌린다.
LINKED = ("data-pipelines", "simulation", "infra", "scripts", "docs", "meetings", ".agents")
COMMON = {"README.md", "__init__.py", "conftest.py", "config.json", "package.json"}
CODE = {".py", ".sh", ".rb", ".conf", ".json", ".yml", ".sql", ".service", ".timer"}
IMPORT = re.compile(r"^\s*(?:from|import)\s.+|import_module\(.+|import_or\w+\(.+", re.M)
# Spark를 켜는 시험은 pyspark를 직접 찾거나 conftest의 spark를 받는다.
SPARK = re.compile(r"importorskip\(.pyspark|def \w+\([^)]*\bspark\b")
SPARK_FROM = ("data-pipelines/transforms/", "contracts/lake/", TESTS)
SPARK_ALL = (
    *CHECKS,
    ".github/workflows/ci.yml",
    "tests/backend/pyproject.toml",
    "tests/backend/requirements-spark.txt",
    TESTS + "conftest.py",
)
SPARK_EACH, SPARK_MOST = 20, 10  # 한 묶음의 시험 수와 묶음의 최대 개수
FILE = re.compile(r"[\w@.-]+\.\w+")


def uses(path: str, text: str) -> set[str]:
    """이 파일이 부르는 이름. 파이썬은 import한 모듈, 나머지는 적어 둔 파일 이름이다."""
    found = set(FILE.findall(text))
    if path.endswith(".py"):
        found |= {word for line in IMPORT.findall(text) for word in re.findall(r"\w+", line)}
    return found


def names(path: str) -> set[str]:
    """다른 파일이 이 파일을 부를 때 쓰는 이름. README.md처럼 흔한 이름은 폴더로만 찾는다."""
    pure = PurePosixPath(path)
    if pure.name in COMMON:
        return set()
    return {pure.name, pure.stem} if pure.suffix == ".py" else {pure.name}


def sources(root: Path) -> dict[str, str]:
    """시험과 LINKED 폴더의 코드. 문서는 다른 파일을 불러 쓰지 않으므로 뺀다."""
    return {
        path.relative_to(root).as_posix(): path.read_text(encoding="utf-8", errors="ignore")
        for folder in (*LINKED, TESTS)
        for path in (root / folder).rglob("*")
        if path.suffix in CODE and path.is_file() and "node_modules" not in path.parts
    }


def backend(changed: list[str], root: Path = ROOT) -> list[str] | None:
    """돌릴 시험 파일. None이면 전부, 빈 목록이면 없음."""
    seeds = []
    for path in changed:
        pure = PurePosixPath(path)
        if re.fullmatch(r"services/\w+/frontend/.+", path):
            continue
        test = path.startswith(TESTS) and pure.name.startswith("test_") and pure.suffix == ".py"
        readme = len(pure.parts) == 1 and pure.suffix == ".md"
        if not (test or readme or pure.parts[0] in LINKED) or path in CHECKS:
            return None
        seeds.append(path)
    return linked(seeds, sources(root))


def linked(seeds: list[str], text: dict[str, str]) -> list[str]:
    """바뀐 파일을 부르는 코드로 넓혀 가며 찾은 시험 파일."""
    used = {path: uses(path, body) for path, body in text.items()}
    picked = {path for path in seeds if path in text}
    for path in seeds:
        # 폴더째 읽는 시험은 파일 이름을 적지 않는다. 설정과 문서는 폴더만 적어 두기도 한다.
        folders = [str(folder) for folder in PurePosixPath(path).parents if "/" in str(folder)]
        picked |= {
            test
            for test, body in text.items()
            if test.startswith(TESTS)
            and any(folder in body for folder in folders)
            and (not path.endswith(".py") or "glob(" in body)
        }
    look = {name for path in [*seeds, *picked] for name in names(path)}
    while more := {path for path in text if path not in picked and used[path] & look}:
        picked |= more
        look = {name for path in more for name in names(path)}
    return sorted(
        path
        for path in picked
        if path.startswith(TESTS) and PurePosixPath(path).name.startswith("test_")
    )


def spark(changed: list[str] | None, root: Path = ROOT) -> list[str]:
    """돌릴 Spark 시험 파일. changed가 None이면 전부."""
    text = sources(root)
    if changed is None or set(changed) & set(SPARK_ALL):
        found = sorted(path for path in text if PurePosixPath(path).name.startswith("test_"))
    else:
        # 배치 코드의 설명에 적힌 파일 이름은 빼고, 실제로 import한 것만 따라간다.
        calls = {
            path: "\n".join(IMPORT.findall(body))
            if path.endswith(".py") and not path.startswith(TESTS)
            else body
            for path, body in text.items()
        }
        seeds = [path for path in changed if path.startswith(SPARK_FROM)]
        found = linked([path for path in seeds if not path.endswith(".md")], calls)
    return [path for path in found if path.startswith(TESTS) and SPARK.search(text[path])]


def spark_parts(files: list[str], root: Path = ROOT) -> list[str]:
    """Spark 시험을 나눠 돌릴 묶음. 예: ["1/2", "2/2"]"""
    tests = sum((root / path).read_text("utf-8").count("\ndef test_") for path in files)
    parts = min(-(-tests // SPARK_EACH), SPARK_MOST)
    return [f"{turn}/{parts}" for turn in range(1, parts + 1)]


def frontend(changed: list[str]) -> list[str]:
    """검사할 화면. CI 자체가 바뀌면 전부."""
    if any(path.startswith(".github/") or path in CHECKS for path in changed):
        return list(SERVICES)
    return [
        name
        for name in SERVICES
        if any(path.startswith(f"services/{name}/frontend/") for path in changed)
    ]


def since(base: str) -> list[str]:
    """base에서 갈라진 뒤 바뀐 파일."""
    diff = subprocess.run(
        ["git", "diff", "--name-only", "--no-renames", "-z", f"{base}...HEAD"],
        cwd=ROOT,
        check=True,
        capture_output=True,
    ).stdout.decode("utf-8")
    changed = [path for path in diff.split("\0") if path]
    if not changed:
        raise SystemExit("FAIL: 바뀐 파일을 찾지 못했습니다.")
    return changed


def main() -> int:
    target, *base = sys.argv[1:]
    changed = since(base[0]) if base and base[0] else None
    if target == "frontend":
        print("\n".join(SERVICES if changed is None else frontend(changed)))
    elif target == "spark":
        print(json.dumps(spark_parts(spark(changed))))
    else:
        tests = None if changed is None else backend(changed)
        print("all" if tests is None else "\n".join(tests))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
