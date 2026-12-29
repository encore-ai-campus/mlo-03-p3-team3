"""시뮬레이션 PC에 가상 사용자 실행기의 새 코드를 설치한다. 돌고 있으면 잠깐 멈췄다가 이어서 돈다.

simulation/live/update.py가 하루 한 번 부른다. root가 필요 없다: python3 install_simulator.py <묶음.tar.gz> [--home ~/tmi-sim]

  ~/tmi-sim/app      지금 코드. 바꾸기 전 코드는 app.old에 한 번 분량만 남긴다
  ~/tmi-sim/data     config.json, state, ad-images. 설치할 때 건드리지 않는다

새 코드가 돌지 못하면 전 코드로 되돌린다. 사람이 멈춰 둔 것(STOP)은 설치한 뒤에도 멈춘 채로 둔다.
동시 접속을 재는 시간(config.json의 peaks)에는 결과가 섞이므로 설치하지 않는다. --force면 한다.
"""

import argparse
import shutil
import subprocess
import sys
import tarfile
import time
from datetime import datetime
from pathlib import Path
from typing import Self

NOTE = "새 코드 설치 중"
STOP_SECONDS = 60  # 진행 중인 방문이 끝나기를 기다리는 시간
START_SECONDS = 150  # cron이 매분 부른다
STEADY_SECONDS = 60


def in_peak(config: dict, now: float) -> bool:
    for peak in config.get("peaks", []):
        begin = datetime.fromisoformat(peak["at"]).timestamp()
        if begin - 300 <= now <= begin + peak["minutes"] * 60 + 300:
            return True
    return False


def swap(home: Path, back: bool = False) -> None:
    """app.new를 app으로, 또는 app.old를 app으로."""
    app, old, new = home / "app", home / "app.old", home / "app.new"
    if back:
        shutil.rmtree(app)
        old.rename(app)
        return
    if old.exists():
        shutil.rmtree(old)
    if app.exists():
        app.rename(old)
    new.rename(app)


class TakenBack(Exception):
    """새 코드가 돌지 못해 전 코드로 되돌렸다. 종료 코드 3으로 알린다."""


class Pause:
    """실행기를 멈추고, 바꾸는 동안 cron이 새로 켜지 못하게 잠근다."""

    def __init__(self, live, data: Path) -> None:
        self.live, self.stop, self.lock = live, data / "STOP", None
        self.path, self.mine = data / "run.lock", False

    def __enter__(self) -> Self:
        if not self.stop.exists():
            self.stop.write_text(f"{datetime.now():%F %T} {NOTE}\n", encoding="utf-8")
            self.mine = True
        until = time.monotonic() + STOP_SECONDS
        while True:
            self.lock = self.live.Lock(self.path)
            if self.lock.take():
                return self
            self.lock.file.close()
            if time.monotonic() > until:
                self.release()
                raise SystemExit("실행기가 멈추지 않아 설치하지 않았습니다.")
            time.sleep(1)

    def release(self) -> None:
        self.lock.file.close()
        if self.mine:
            self.stop.unlink(missing_ok=True)

    def __exit__(self, *_) -> None:
        self.release()


def runs(data: Path, since: float) -> str:
    """새 코드가 켜져 계속 도는지. 문제가 없으면 빈 글자."""
    beat, stop = data / "heartbeat", data / "STOP"
    fresh = lambda after: beat.exists() and beat.stat().st_mtime >= after
    until = time.monotonic() + START_SECONDS
    while not fresh(since):
        if stop.exists() or time.monotonic() > until:
            return "켜지지 않음"
        time.sleep(1)
    until = time.monotonic() + STEADY_SECONDS
    while time.monotonic() < until:
        if stop.exists():
            return "켜진 뒤 멈춤: " + stop.read_text(encoding="utf-8").strip()
        time.sleep(1)
    return "" if fresh(time.time() - 30) else "켜진 뒤 응답이 없음"


def install(bundle: Path, home: Path, force: bool = False) -> str:
    data, new = home / "data", home / "app.new"
    if not (data / "config.json").exists():
        raise SystemExit(
            f"{data / 'config.json'}이 없습니다. 처음에는 사람이 만들어 둡니다."
        )
    if new.exists():
        shutil.rmtree(new)
    try:
        # 1. 돌고 있는 것을 건드리지 않고 새 코드를 풀어, 회원 표를 만들고 설정을 읽어 본다.
        with tarfile.open(bundle) as tar:
            tar.extractall(new, filter="data")
        code = new / "simulation/live"
        subprocess.run([sys.executable, str(code / "prepare.py")], check=True)
        sys.path.insert(0, str(code))
        import live

        config = live.load_config(data / "config.json")
        print(live.check(config), flush=True)
        # 바꾼 뒤에는 이 폴더가 없으므로 오늘 계획을 미리 읽는다.
        plan = live.day_plan(config, datetime.now(live.plan_day.KST).date())
        if in_peak(config, time.time()) and not force:
            raise SystemExit("동시 접속을 재는 시간이라 설치하지 않았습니다.")
    except BaseException:
        shutil.rmtree(new, ignore_errors=True)
        raise

    # 2. 멈추고 바꾼다. 시작한 방문은 되풀이하지 않고, 남은 방문은 새 코드가 이어서 한다.
    first = not (home / "app").exists()
    with Pause(live, data) as pause:
        swap(home)
    began = time.time()
    if not pause.mine:
        return "설치함. 사람이 멈춰 둔 상태라 켜지 않았습니다."
    if not any(visit["start"] > began + START_SECONDS for visit in plan):
        return "설치함. 오늘 남은 방문이 없어 도는 것은 확인하지 않았습니다."
    if first:
        return "처음 설치함. crontab은 사람이 등록합니다."

    # 3. 돌지 못하면 전 코드로 되돌린다.
    if problem := runs(data, began):
        stop = data / "STOP"
        # 새 코드가 스스로 멈춘 것만 푼다. 그사이 사람이 멈췄으면 그대로 둔다.
        if stop.exists() and live.AUTO in stop.read_text(encoding="utf-8"):
            stop.unlink()
        with Pause(live, data):
            swap(home, back=True)
        raise TakenBack(f"새 코드가 돌지 못해 전 코드로 되돌렸습니다. {problem}")
    return "설치함. 새 코드로 이어서 돌고 있습니다."


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="가상 사용자 실행기 설치")
    ap.add_argument("bundle", type=Path)
    ap.add_argument("--home", type=Path, default=Path.home() / "tmi-sim")
    ap.add_argument(
        "--force", action="store_true", help="동시 접속을 재는 시간에도 설치한다"
    )
    args = ap.parse_args()
    try:
        print(install(args.bundle, args.home.expanduser(), args.force))
    except TakenBack as problem:
        print(problem)
        raise SystemExit(3) from None


if __name__ == "__main__":
    main()
