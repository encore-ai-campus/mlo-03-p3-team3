"""PR 전 로컬 검증 진입점. GitHub Actions CI와 같은 검사를 같은 순서로 실행한다.

사용법(저장소 루트, Python 3.12+):
    python scripts/verify.py            # 전체
    python scripts/verify.py backend    # backend | frontend | repo 중 선택
"""

import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BACKEND_TESTS = ROOT / "tests/backend"
SERVICES = ROOT / "services"
SERVICE_NAMES = ("sns", "admin", "advertiser")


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


def steps(target: str) -> list[tuple[str, list[str], Path]]:
    py = backend_python()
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
            ("백엔드 pytest", [py, "-m", "pytest", "-p", "no:cacheprovider"], BACKEND_TESTS),
        ]
    )
    frontend = []
    if target in {"all", "frontend"}:
        npm_command = npm()
        for service in SERVICE_NAMES:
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
        raise SystemExit(f"알 수 없는 대상: {target} (backend | frontend | repo | all)")
    return groups[target]


def main() -> int:
    target = sys.argv[1] if len(sys.argv) > 1 else "all"
    env = {**os.environ, "PYTHONUTF8": "1"}
    for name, argv, cwd in steps(target):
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
