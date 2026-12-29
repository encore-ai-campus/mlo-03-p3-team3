"""깃의 main에 새 실행기 코드가 있으면 받아서 설치한다. 시뮬레이션 PC에서 cron이 하루 한 번 부른다.

    python3 update.py            # 바뀐 것이 있을 때만 설치한다
    python3 update.py --check    # 있는지만 본다
    python3 update.py --force    # 측정 시간이거나, 전에 되돌린 코드여도 설치한다

멈추고 바꾸고 되돌리는 일은 받은 코드의 infra/jenkins/install_simulator.py가 한다.
공개 저장소를 읽기만 하므로 비밀번호나 키가 필요 없다.
"""

import argparse
import os
import subprocess
import sys
import tempfile
from datetime import datetime
from pathlib import Path

REPO = "https://github.com/encore-ai-campus/mlo-03-p3-team3.git"
PATHS = ["simulation", "data-pipelines/ingestion/trends"]
INSTALLER = "infra/jenkins/install_simulator.py"
TAKEN_BACK = 3  # 설치 스크립트가 전 코드로 되돌렸을 때의 종료 코드


def git(folder: Path, *command: str) -> str:
    done = subprocess.run(
        ["git", "-C", str(folder), *command],
        capture_output=True,
        encoding="utf-8",
        timeout=300,
        env=os.environ | {"GIT_TERMINAL_PROMPT": "0"},
    )
    if done.returncode:
        raise SystemExit(f"깃에서 받지 못했습니다: {done.stderr.strip()[-300:]}")
    return done.stdout


def fetch(folder: Path, repo: str) -> tuple[str, str]:
    """main의 마지막 커밋과, 실행기에 쓰는 파일들의 내용을 나타내는 값."""
    if not (folder / "HEAD").exists():
        folder.mkdir(parents=True, exist_ok=True)
        git(folder, "init", "-q", "--bare")
    git(folder, "fetch", "-q", "--depth", "1", repo, "+refs/heads/main:refs/heads/main")
    # 서비스만 바뀐 병합에는 다시 설치하지 않도록 커밋이 아니라 내용으로 견준다.
    trees = [git(folder, "rev-parse", f"main:{path}").strip() for path in PATHS]
    return git(folder, "rev-parse", "main").strip(), "-".join(trees)


def read(file: Path) -> str:
    return file.read_text(encoding="utf-8").strip() if file.exists() else ""


def update(home: Path, repo: str = REPO, force: bool = False, look: bool = False) -> str:
    source, failed = home / "source.git", home / "failed"
    commit, version = fetch(source, repo)
    # VERSION은 코드와 같은 폴더에 있어 되돌리면 함께 되돌아간다.
    if read(home / "app/VERSION") == version:
        return f"새 코드가 없습니다. ({commit[:8]})"
    if read(failed) == version and not force:
        return f"전에 돌지 못해 되돌린 코드라 설치하지 않았습니다. ({commit[:8]})"
    if look:
        return f"새 코드가 있습니다. ({commit[:8]})"

    with tempfile.TemporaryDirectory() as temp:
        bundle, installer = Path(temp) / "simulator.tar.gz", Path(temp) / "install.py"
        mark = f"--add-virtual-file=VERSION:{version}"
        git(source, "archive", "--format=tar.gz", "-o", str(bundle), mark, commit, *PATHS)
        installer.write_text(git(source, "show", f"{commit}:{INSTALLER}"), encoding="utf-8")
        command = [sys.executable, str(installer), str(bundle), "--home", str(home)]
        path = [str(home / "lib"), os.environ.get("PYTHONPATH", "")]
        code = subprocess.run(
            command + ["--force"] * force,
            env=os.environ | {"PYTHONPATH": os.pathsep.join(filter(None, path))},
        ).returncode
    if code == TAKEN_BACK:
        failed.write_text(version, encoding="utf-8")
    if code:
        raise SystemExit(f"설치하지 못했습니다. ({commit[:8]})")
    failed.unlink(missing_ok=True)
    return f"설치를 마쳤습니다. ({commit[:8]})"


def main() -> None:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", line_buffering=True)
    ap = argparse.ArgumentParser(description="가상 사용자 실행기 자동 갱신")
    ap.add_argument("--home", type=Path, default=Path.home() / "tmi-sim")
    ap.add_argument("--repo", default=REPO)
    ap.add_argument("--check", action="store_true", help="새 코드가 있는지만 본다")
    ap.add_argument("--force", action="store_true", help="측정 시간이거나 되돌린 코드여도 설치한다")
    args = ap.parse_args()
    print(f"{datetime.now():%F %T} main 확인")
    print(update(args.home.expanduser().resolve(), args.repo, args.force, args.check))


if __name__ == "__main__":
    main()
