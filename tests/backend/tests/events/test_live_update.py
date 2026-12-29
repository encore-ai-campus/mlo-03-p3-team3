"""main의 새 실행기 코드를 받아 설치하는 simulation/live/update.py. 임시 깃 저장소만 쓴다."""

import importlib.util
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[4]
_spec = importlib.util.spec_from_file_location("sim_update", ROOT / "simulation/live/update.py")
updater = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(updater)

# 진짜 설치 스크립트 대신 묶음을 app에 풀고, 받은 인자를 적고, 정해 둔 종료 코드로 끝난다.
FAKE = """
import os, sys, tarfile
from pathlib import Path
home = Path(sys.argv[sys.argv.index("--home") + 1])
with (home / "calls").open("a") as file:
    file.write(("force" if "--force" in sys.argv else "plain") + "\\n")
assert str(home / "lib") in os.environ["PYTHONPATH"]
if not {code}:
    with tarfile.open(sys.argv[1]) as tar:
        tar.extractall(home / "app", filter="data")
sys.exit({code})
"""


@pytest.fixture
def world(tmp_path):
    """깃 저장소와 설치할 폴더. push(파일=내용)는 main에 커밋한다."""
    repo, home = tmp_path / "repo", tmp_path / "home"
    repo.mkdir()
    home.mkdir()

    def git(*command):
        who = ["-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false"]
        subprocess.run(["git", "-C", str(repo), *who, *command], check=True, capture_output=True)

    def push(code=0, **files):
        for name, text in {updater.INSTALLER: FAKE.format(code=code), **files}.items():
            path = repo / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        git("add", "-A")
        git("commit", "-q", "--allow-empty", "-m", "c")

    git("init", "-q", "-b", "main")
    push(**{"simulation/a.py": "1", "data-pipelines/ingestion/trends/b.py": "1"})
    return home, push, lambda **more: updater.update(home, str(repo), **more)


def calls(home) -> list[str]:
    file = home / "calls"
    return file.read_text().split() if file.exists() else []


def test_installs_only_when_the_simulator_changed(world):
    home, push, go = world
    assert "새 코드가 있습니다" in go(look=True) and not calls(home)
    assert "설치를 마쳤습니다" in go()
    assert (home / "app/simulation/a.py").read_text() == "1"
    assert "새 코드가 없습니다" in go()
    push(**{"services/web.py": "서비스만 바뀜"})
    assert "새 코드가 없습니다" in go()
    push(**{"simulation/a.py": "2"})
    assert "설치를 마쳤습니다" in go()
    assert (home / "app/simulation/a.py").read_text() == "2"
    assert calls(home) == ["plain", "plain"]


def test_code_taken_back_is_not_tried_every_day(world):
    home, push, go = world
    go()
    push(code=updater.TAKEN_BACK, **{"simulation/a.py": "고장"})
    with pytest.raises(SystemExit, match="설치하지 못했습니다"):
        go()
    assert "되돌린 코드라" in go() and len(calls(home)) == 2
    with pytest.raises(SystemExit):
        go(force=True)
    assert calls(home)[-1] == "force"
    push(**{"simulation/a.py": "고침"})
    assert "설치를 마쳤습니다" in go() and not (home / "failed").exists()


def test_refused_install_is_tried_again(world):
    home, push, go = world
    push(code=1)  # 측정 시간이거나 점검에 걸림
    for _ in range(2):
        with pytest.raises(SystemExit, match="설치하지 못했습니다"):
            go()
    assert len(calls(home)) == 2 and not (home / "app").exists()


def test_unreachable_repository_changes_nothing(world, tmp_path):
    home, _, go = world
    go()
    with pytest.raises(SystemExit, match="깃에서 받지 못했습니다"):
        updater.update(home, str(tmp_path / "없는 저장소"))
    assert len(calls(home)) == 1


def test_exit_code_matches_the_installer():
    installer = (ROOT / updater.INSTALLER).read_text(encoding="utf-8")
    assert f"raise SystemExit({updater.TAKEN_BACK})" in installer
