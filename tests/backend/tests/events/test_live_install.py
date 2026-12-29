"""실행기를 새 코드로 바꾸는 infra/jenkins/install_simulator.py. 밖으로 접속하지 않는다."""

import importlib.util
import json
import tarfile
import threading
import time
from datetime import datetime, timedelta

import pytest

from tests.events.test_live_simulator import CONFIG, Path, live, persona

ROOT = Path(__file__).resolve().parents[4]
_spec = importlib.util.spec_from_file_location(
    "install_simulator", ROOT / "infra/jenkins/install_simulator.py"
)
setup = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(setup)


@pytest.fixture
def place(tmp_path, monkeypatch):
    """옛 코드가 깔린 PC. 새 코드 묶음을 설치하는 함수를 준다."""
    for name, value in {"STOP_SECONDS": 3, "START_SECONDS": 3, "STEADY_SECONDS": 1}.items():
        monkeypatch.setattr(setup, name, value)
    home = tmp_path / "home"
    (home / "data").mkdir(parents=True)
    (home / "app").mkdir()
    (home / "app/version").write_text("옛 코드", encoding="utf-8")
    (home / "data/members.txt").write_text("그대로", encoding="utf-8")
    source = tmp_path / "source/simulation/live"
    source.mkdir(parents=True)
    (source / "prepare.py").write_text("", encoding="utf-8")
    today = datetime.now(live.plan_day.KST)
    late = [{"start": time.time() + 9999, "account": 1}]

    def day_plan(*_):
        assert (home / "app.new").exists()  # 회원 표가 이 폴더에 있어 바꾼 뒤에는 읽지 못한다
        return late

    monkeypatch.setattr(live, "day_plan", day_plan)
    monkeypatch.setattr(live, "abilities", lambda _: [])

    def go(prepare="", force=False, **changes):
        (source / "prepare.py").write_text(prepare, encoding="utf-8")
        (source.parents[1] / "version").write_text("새 코드", encoding="utf-8")
        config = CONFIG | {"days": {today.date().isoformat(): 3}} | changes
        (home / "data/config.json").write_text(json.dumps(config), encoding="utf-8")
        bundle = tmp_path / "bundle.tar.gz"
        with tarfile.open(bundle, "w:gz") as tar:
            tar.add(source.parents[1], ".")
        return setup.install(bundle, home, force)

    return home, go


def version(home) -> str:
    return (home / "app/version").read_text(encoding="utf-8")


@pytest.fixture
def cron(place):
    """매분 실행기를 부르는 cron 대신, 새 코드로 바뀌고 STOP이 없으면 심장박동을 남긴다."""
    home, _ = place
    over, wants = threading.Event(), {"새 코드"}

    def beat():
        while not over.wait(0.1):
            if version_or_none(home) in wants and not (home / "data/STOP").exists():
                (home / "data/heartbeat").write_text("1", encoding="utf-8")

    thread = threading.Thread(target=beat, daemon=True)
    thread.start()
    yield wants
    over.set()
    thread.join()


def version_or_none(home):
    try:
        return version(home)
    except OSError:
        return None


def test_new_code_goes_on_and_data_stays(place, cron):
    home, go = place
    assert "이어서 돌고" in go()
    assert version(home) == "새 코드"
    assert (home / "app.old/version").read_text(encoding="utf-8") == "옛 코드"
    assert (home / "data/members.txt").read_text(encoding="utf-8") == "그대로"
    assert not (home / "data/STOP").exists() and not (home / "app.new").exists()


def test_broken_bundle_changes_nothing(place):
    home, go = place
    with pytest.raises(Exception, match="non-zero"):
        go("raise SystemExit(3)")
    assert version(home) == "옛 코드"
    assert not (home / "data/STOP").exists() and not (home / "app.new").exists()


def test_code_that_does_not_start_is_taken_back(place):
    home, go = place
    with pytest.raises(setup.TakenBack, match="전 코드로 되돌렸습니다"):
        go()
    assert version(home) == "옛 코드" and not (home / "data/STOP").exists()


def test_stop_by_a_person_stays(place):
    home, go = place
    (home / "data/STOP").write_text("사람이 멈춤", encoding="utf-8")
    assert "켜지 않았습니다" in go()
    assert version(home) == "새 코드"
    assert (home / "data/STOP").read_text(encoding="utf-8") == "사람이 멈춤"


@pytest.mark.parametrize(("why", "stays"), [("사람이 멈춤", True), (live.AUTO, False)])
def test_stop_after_the_change(place, monkeypatch, why, stays):
    """새 코드가 스스로 멈췄으면 전 코드가 이어서 돌고, 사람이 멈췄으면 계속 멈춰 있다."""
    home, go = place
    real = setup.runs

    def runs(data, since):
        (data / "STOP").write_text(why, encoding="utf-8")
        return real(data, since)

    monkeypatch.setattr(setup, "runs", runs)
    with pytest.raises(setup.TakenBack, match="되돌렸습니다"):
        go()
    assert version(home) == "옛 코드" and (home / "data/STOP").exists() == stays


def test_waits_for_the_runner_to_finish(place):
    home, go = place
    lock = live.Lock(home / "data/run.lock")
    assert lock.take()
    try:
        with pytest.raises(SystemExit, match="멈추지 않아"):
            go()
    finally:
        lock.file.close()
    assert version(home) == "옛 코드" and not (home / "data/STOP").exists()


def test_not_during_a_peak(place, cron):
    home, go = place
    at = (datetime.now(live.plan_day.KST) - timedelta(minutes=5)).isoformat()
    peaks = [{"at": at, "people": 300, "minutes": 20}]
    with pytest.raises(SystemExit, match="동시 접속을 재는 시간"):
        go(peaks=peaks)
    assert version(home) == "옛 코드"
    assert "이어서 돌고" in go(peaks=peaks, force=True)


def test_check_reads_the_shipped_example(monkeypatch):
    config = live.load_config(ROOT / "simulation/live/config.example.json")
    monkeypatch.setattr(live, "abilities", lambda _: ["question"])
    monkeypatch.setattr(live.plan_day, "load", lambda _: [persona(n) for n in range(60)])
    text = live.check(config)
    assert "방문 0번, 0명" in text and text.endswith("켤 기능: question")
