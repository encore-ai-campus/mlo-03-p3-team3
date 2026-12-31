"""PR 전 로컬 검증 진입점. GitHub Actions CI와 같은 검사를 같은 순서로 실행한다.

사용법(저장소 루트, Python 3.12+):
    python scripts/verify.py            # 전체
    python scripts/verify.py backend    # backend | frontend | repo 중 선택
    python scripts/verify.py backend --since origin/develop   # 바뀐 것과 관련된 검사만(PR의 CI)
    python scripts/verify.py backend --part 1/2   # 시험 파일을 둘로 나눈 것 중 첫째(CI)
    python scripts/verify.py spark --since origin/develop   # Spark 시험(pyspark, Java 17 필요)
"""

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

import affected

ROOT = Path(__file__).resolve().parents[1]
BACKEND_TESTS = ROOT / "tests/backend"
SERVICES = ROOT / "services"
SERVICE_NAMES = ("sns", "admin", "advertiser")
# 시험 자료가 작아 Spark 하나에 CPU 두 개면 충분하다. 대신 여러 개를 동시에 켠다.
# 짧은 시험이라 Java가 코드를 깊게 최적화하지 않게 한다. CI에서 시험 시간이 22% 줄었다.
SPARK_ARGS = (
    "--master local[2] --driver-memory 1g --conf spark.ui.enabled=false "
    "--driver-java-options '-XX:TieredStopAtLevel=1 -XX:+UseSerialGC' pyspark-shell"
)


def backend_python() -> str:
    for candidate in (
        BACKEND_TESTS / ".venv/Scripts/python.exe",
        BACKEND_TESTS / ".venv/bin/python",
    ):
        if candidate.exists():
            return str(candidate)
    return sys.executable


def npm() -> str:
    found = shutil.which("npm")
    if not found:
        raise SystemExit("FAIL: npm을 찾을 수 없습니다. Node.js 24를 설치하세요.")
    return found


def steps(target: str, base: str = "", part: str = "1/1") -> list[tuple[str, list[str], Path]]:
    py = backend_python()
    changed = affected.since(base) if base else None
    if target == "spark":
        files = affected.spark(changed)
        if not files:
            raise SystemExit("FAIL: 바뀐 것과 관련된 Spark 시험이 없습니다.")
        run = [py, "-m", "pytest", "-p", "no:cacheprovider", "-n", "4", "--maxschedchunk=1"]
        run += ["--durations=15", f"--spark-part={part}"]
        chosen = [str((ROOT / path).relative_to(BACKEND_TESTS)) for path in files]
        return [("Spark pytest", [*run, *chosen], BACKEND_TESTS)]
    backend = []
    for service in SERVICE_NAMES:
        cwd = SERVICES / service / "backend"
        backend.extend(
            [
                (f"{service} Ruff 검사", [py, "-m", "ruff", "check", "."], cwd),
                (f"{service} Ruff 포맷", [py, "-m", "ruff", "format", "--check", "."], cwd),
            ]
        )
    backend.extend(
        [
            ("테스트 Ruff 검사", [py, "-m", "ruff", "check", "."], BACKEND_TESTS),
            ("테스트 Ruff 포맷", [py, "-m", "ruff", "format", "--check", "."], BACKEND_TESTS),
        ]
    )
    tests = None if changed is None else affected.backend(changed)
    if part != "1/1":
        turn, parts = map(int, part.split("/"))
        if tests is None:
            found = (BACKEND_TESTS / "tests").rglob("test_*.py")
            tests = sorted(path.relative_to(ROOT).as_posix() for path in found)
        tests = tests[turn - 1 :: parts]
    if tests == []:
        print("백엔드 pytest: 여기서 돌릴 시험이 없습니다(NOT_RUN).")
    else:
        # 가상 회원 표는 처음 쓰는 시험이 만든다. 나눠 돌리면 동시에 만들다 깨지므로 먼저 만든다.
        people = ROOT / "simulation/live/prepare.py"
        backend.append(("시험용 회원 표", [py, str(people)], ROOT))
        # 시험마다 DB 파일을 따로 써서 동시에 돌려도 섞이지 않는다.
        run = [py, "-m", "pytest", "-p", "no:cacheprovider", "-n", "auto", "--maxprocesses=8"]
        chosen = [str((ROOT / path).relative_to(BACKEND_TESTS)) for path in tests or ()]
        backend.append(("백엔드 pytest", [*run, *chosen], BACKEND_TESTS))
    frontend = []
    if target in {"all", "frontend"}:
        npm_command = npm()
        for service in SERVICE_NAMES if changed is None else affected.frontend(changed):
            cwd = SERVICES / service / "frontend"
            for command in ("lint", "test", "build"):
                frontend.append((f"{service} {command}", [npm_command, "run", command], cwd))
    repo = [
        ("team skills", [sys.executable, "scripts/verify_team_skills.py"], ROOT),
        (
            "release script tests",
            [sys.executable, "-m", "unittest", "discover", "-s", "scripts", "-p", "test_*.py"],
            ROOT,
        ),
    ]
    groups = {"backend": backend, "frontend": frontend, "repo": repo}
    if target == "all":
        return backend + frontend + repo
    if target not in groups:
        raise SystemExit(f"알 수 없는 대상: {target} (backend | frontend | repo | spark | all)")
    return groups[target]


def main() -> int:
    args = argparse.ArgumentParser()
    args.add_argument("target", nargs="?", default="all")
    args.add_argument("--since", default="")
    args.add_argument("--part", default="1/1")
    args = args.parse_args()
    env = {**os.environ, "PYTHONUTF8": "1"}
    env.setdefault("PYSPARK_SUBMIT_ARGS", SPARK_ARGS)
    for name, argv, cwd in steps(args.target, args.since, args.part):
        shown = " ".join([Path(argv[0]).name, *argv[1:]])
        print(f"== {name}: {shown}")
        code = subprocess.run(argv, cwd=cwd, env=env).returncode
        if code != 0:
            print(f"FAIL: {name} (exit {code}) — 이후 단계는 실행하지 않았습니다(NOT_RUN).")
            return code
        print(f"PASS: {name}")
    print("PASS: 전체 검사 통과")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
