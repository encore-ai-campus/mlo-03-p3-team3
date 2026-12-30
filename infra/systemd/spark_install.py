"""Gateway 전용. 검색 타이머의 이름과 실행 시계를 유지하고 서비스만 전환한다."""

import argparse
import fcntl
import hashlib
import os
import pwd
import re
import signal
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path("/opt/tmi-spark")
SYSTEM = Path("/etc/systemd/system")
LOCK = Path("/var/lib/tmi-spark/batch.lock")
STAMPS = Path("/var/lib/systemd/timers")
PREFIX = "tmi-search-batch@"
TEMPLATE = PREFIX + ".service"
LAKE = "tmi-spark-batch@lake_daily.service"
LEGACY = ROOT / "search-f8150c4"
LEGACY_LAKE = LAKE + ".d/509-search-release.conf"
LAKE_OVERRIDE = LAKE + ".d/90-current.conf"
OVERRIDE = TEMPLATE + ".d/90-current.conf"
RUNNER = "/bin/bash data-pipelines/transforms/run_batch.sh"
# #509에서 실측한 실행 파일 및 lake_daily 전용 override만 인수한다.
KNOWN = {
    LEGACY / "scheduled.sh": "d2443305758b2787f787cf79d7a5d541844145976c3e85cf5704586e2c2068f9",
    LEGACY / "gates.py": "cba87ccaad5b2f933bc984c4a56598a68a7ddf8d26387b9fbcbec3150b487212",
    SYSTEM / TEMPLATE: "16517007a8548ba15aba3d904c7889384e7950a9560b01594ecdabff9a0896c3",
    SYSTEM / LEGACY_LAKE: "1f8dc96b38b785a86e2fa431c5bbb001c9e0fdf88ec5298d2242578999475999",
}
SLOTS = {
    "rank_recent": "*:02",
    "hourly_tags": "*:06",
    "search_daily": "07:16",
    "search_quality_hourly": "07:28",
    "search_rank_hourly": "07:37",
    "search_reformulations_daily": "07:45",
    "keyword_gap_daily": "07:52",
}
TIMERS = {PREFIX + slot + ".timer" for slot in SLOTS}
KST = ZoneInfo("Asia/Seoul")


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def ctl(*args):
    # ExecStart 등의 내용을 로그에 출력하지 않는다.
    return subprocess.check_output(
        ["systemctl", "--no-pager", "--no-legend", "--plain", *args],
        text=True,
        timeout=40,
        stderr=subprocess.DEVNULL,
    ).strip()


def show(name, fields):
    output = ctl("show", name, "-p", fields)
    return dict(line.split("=", 1) for line in output.splitlines() if "=" in line)


def existing(path):
    require(
        not path.is_symlink() and path.parent.resolve() == path.parent, f"unexpected link: {path}"
    )
    return path.read_bytes() if path.exists() else None


def check_other(name, command, calendar):
    """이름이 달라도 작업, 모드, 인자와 예약 시각을 확인한다. 미등록 구현은 인수하지 않는다."""
    slots = [slot for slot in SLOTS if re.search(rf"\b{slot}\b", command)]
    recent = re.search(r"--recent(?:=|\s+)(\d+)\b", command)
    if "search_rank_hourly" in slots and recent:
        slots = ["rank_recent"]
    if not slots:
        require(
            PREFIX not in command and "scheduled.sh" not in command, f"unknown search timer: {name}"
        )
        return
    slot = slots[0]
    same_time = f"OnCalendar=*-*-* {SLOTS[slot]}:00 Asia/Seoul ;" in calendar
    if slot == "rank_recent":
        mode = "recent " + (recent[1] if recent else "alias")
    elif slot == "hourly_tags":
        mode = "hourly"
    else:
        mode = "date" if "--date" in command else "daily"
    raise RuntimeError(f"unmanaged search timer {name}: {slot} {mode}, same clock={same_time}")


def timer_names():
    # 실행 중인 transient timer, 비활성 상태지만 설치된 timer, 별명과 명시적 Unit=까지 검사한다.
    names = set()
    for command in ("list-units", "list-unit-files"):
        lines = ctl(command, "--all", "--full", "--type=timer").splitlines()
        names.update(line.split()[0] for line in lines if line.strip())
    return names


def inventory():
    names = timer_names()
    for name in sorted(names - TIMERS):
        if name.endswith("@.timer"):
            continue
        info = show(name, "Triggers,TimersCalendar,LoadState")
        targets = info.get("Triggers", "").split() or [name.removesuffix(".timer") + ".service"]
        for target in targets:
            service = show(target, "ExecStart,ExecStartPre,ExecStartPost,WorkingDirectory,Id")
            command = " ".join([name, target, *service.values()])
            check_other(name, command, info.get("TimersCalendar", ""))
    return names & TIMERS


def idle(name):
    state = show(name, "ActiveState,SubState,Job")
    require(
        state.get("ActiveState") in {"inactive", "failed"}
        and not state.get("Job")
        and state.get("SubState") in {"dead", "failed"},
        f"busy or retry pending: {name}",
    )


def mapping(mode, *, activating=False):
    """실제 service 인자와 배포 경로를 확인한다. 구 래퍼의 모드·인자는 KNOWN 해시로 고정한다."""
    old = mode == "legacy"
    drop = mode == "converted"
    directory = str(LEGACY if old else ROOT / "current")
    for slot, clock in SLOTS.items():
        timer = PREFIX + slot + ".timer"
        service = PREFIX + slot + ".service"
        t = show(
            timer,
            "FragmentPath,Triggers,TimersCalendar,TimersMonotonic,Persistent,"
            "ActiveState,SubState,UnitFileState,DropInPaths,NeedDaemonReload,NextElapseUSecRealtime",
        )
        calendar = t.get("TimersCalendar", "")
        require(
            t.get("FragmentPath") == str(SYSTEM / timer)
            and t.get("Triggers") == service
            and not t.get("DropInPaths")
            and t.get("NeedDaemonReload") == "no"
            and t.get("Persistent") == "no"
            and f"OnCalendar=*-*-* {clock}:00 Asia/Seoul ;" in calendar
            and calendar.count("OnCalendar=") == 1
            and not t.get("TimersMonotonic"),
            f"timer mismatch: {timer}",
        )
        if activating:
            require(
                t.get("ActiveState") == "inactive" and t.get("UnitFileState") == "disabled",
                f"unexpected activation: {timer}",
            )
        else:
            require(
                t.get("ActiveState") == "active"
                and t.get("SubState") == "waiting"
                and t.get("UnitFileState") == "enabled"
                and t.get("NextElapseUSecRealtime") not in (None, "", "n/a", "infinity"),
                f"not waiting: {timer}",
            )
        idle(service)
        cmd = "/bin/bash scheduled.sh" if old else RUNNER + " --scheduled"
        check_service(service, TEMPLATE, directory, cmd + " " + slot, [OVERRIDE] if drop else [])
    idle(LAKE)
    overrides = [LEGACY_LAKE] if old or drop else []
    if drop:
        overrides.append(LAKE_OVERRIDE)
    check_service(LAKE, "tmi-spark-batch@.service", directory, RUNNER + " lake_daily", overrides)


def check_service(name, template, directory, command, drops):
    s = show(name, "FragmentPath,WorkingDirectory,ExecStart,DropInPaths,NeedDaemonReload,Restart")
    require(
        s.get("FragmentPath") == str(SYSTEM / template)
        and s.get("WorkingDirectory") == directory
        and f"argv[]={command} ;" in s.get("ExecStart", "")
        and s.get("ExecStart", "").count("argv[]=") == 1
        and s.get("DropInPaths", "").split() == [str(SYSTEM / f) for f in drops]
        and s.get("NeedDaemonReload") == "no"
        and (name == LAKE or s.get("Restart") == "no"),
        f"service mismatch: {name}",
    )


def inspect(source):
    names = inventory()
    require(not names or names == TIMERS, "partial search timer set")
    for slot, clock in SLOTS.items():
        name = PREFIX + slot + ".timer"
        data = (source / name).read_bytes()
        text = data.decode().splitlines()
        require(
            [l for l in text if l.startswith("OnCalendar=")]
            == [f"OnCalendar=*-*-* {clock}:00 Asia/Seoul"]
            and "Persistent=false" in text
            and f"Unit={PREFIX}{slot}.service" in text,
            f"bad packaged timer: {name}",
        )
        require(existing(SYSTEM / name) == (data if names else None), f"unrecognized timer: {name}")
    installed = existing(SYSTEM / TEMPLATE)
    if installed is not None and installed != (source / TEMPLATE).read_bytes():
        mode = "converted" if existing(SYSTEM / OVERRIDE) else "legacy"
        for path, digest in KNOWN.items():
            if mode == "converted" and path.parent == LEGACY:
                continue
            require(
                hashlib.sha256(existing(path) or b"").hexdigest() == digest,
                f"unknown #509 file: {path}",
            )
        require(names, "unmanaged search service")
        for path, data in overrides().items():
            require(
                existing(SYSTEM / path) == (data if mode == "converted" else None),
                f"override mismatch: {path}",
            )
    else:
        require((installed is not None) == bool(names), "incomplete search installation")
        for path in (OVERRIDE, LEGACY_LAKE, LAKE_OVERRIDE):
            require(existing(SYSTEM / path) is None, f"unexpected override: {path}")
        mode = "official" if names else "fresh"
    if names:
        mapping(mode)
    return mode


def overrides():
    # 이전 파일을 지우지 않는다. 기존 509-search-release.conf 뒤에 적용한다.
    wd = "[Service]\nWorkingDirectory=/opt/tmi-spark/current\n"
    return {
        LAKE_OVERRIDE: wd.encode(),
        OVERRIDE: (wd + f"ExecStart=\nExecStart={RUNNER} --scheduled %i\n").encode(),
    }


def manifest(directory):
    files = {}
    for path in directory.rglob("*"):
        require(not path.is_symlink(), f"unexpected link: {path}")
        if path.is_file():
            files[path.relative_to(directory)] = hashlib.sha256(path.read_bytes()).digest()
    return files


def replace(path, data):
    if data is None:
        path.unlink(missing_ok=True)
        return
    path.parent.mkdir(exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as temp:
        temp.write(data)
    try:
        os.chmod(temp.name, 0o644)
        os.replace(temp.name, path)
    finally:
        Path(temp.name).unlink(missing_ok=True)


def link(release):
    current = ROOT / "current"
    if release is None:
        current.unlink(missing_ok=True)
        return
    with tempfile.TemporaryDirectory(dir=ROOT) as directory:
        new = Path(directory) / "current"
        new.symlink_to(release)
        new.replace(current)


@contextmanager
def batch_lock(fresh):
    # 운영 파일을 새로 만들거나 소유자를 바꾸지 않는다. 최초 설치에는 아직 잠금이 없다.
    if not LOCK.exists():
        require(fresh, "missing batch lock")
        yield
        return
    require(LOCK.is_file() and LOCK.resolve() == LOCK, "unexpected lock path")
    with LOCK.open("rb") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def prepare_lock():
    # 첫 예약 전에 서비스 계정으로 파일을 소유하게 한다. 기존 파일에는 쓰지 않는다.
    if LOCK.exists():
        return
    user = pwd.getpwnam("tmi-spark")
    if not LOCK.parent.exists():
        LOCK.parent.mkdir(mode=0o700)
        os.chown(LOCK.parent, user.pw_uid, user.pw_gid)
    require(LOCK.parent.resolve() == LOCK.parent, "unexpected lock directory")
    with LOCK.open("xb") as handle:
        os.fchown(handle.fileno(), user.pw_uid, user.pw_gid)


def window():
    # 배포 전 구간이 아니라 경로를 바꾸는 짧은 구간에만 적용한다.
    now = datetime.now(KST)
    for clock in (*SLOTS.values(), "05:20"):
        h, m = clock.split(":")
        period = 3600 if h == "*" else 86400
        at = (0 if h == "*" else int(h) * 3600) + int(m) * 60
        seconds = (now.hour * 3600 + now.minute * 60 + now.second - at) % period
        require(30 < seconds < period - 90, f"near schedule {clock}, retry later")
    return time.monotonic()


def stream_state(name):
    state = show(name, "ActiveState,UnitFileState,NRestarts,InvocationID")
    require(state.get("ActiveState") in {"active", "inactive", "failed"}, f"busy stream: {name}")
    require(state.get("UnitFileState") in {"enabled", "disabled"}, f"unmanaged stream: {name}")
    return state["UnitFileState"] == "enabled", state["ActiveState"] == "active"


def healthy(name):
    s = show(name, "ActiveState,NRestarts,InvocationID")
    require(
        s.get("ActiveState") == "active" and s.get("NRestarts") == "0" and s.get("InvocationID"),
        f"unhealthy stream: {name}",
    )
    return s["InvocationID"]


def steady(streams):
    for name in streams:
        deadline = time.monotonic() + int(os.environ.get("READY_SECONDS", "900"))
        while True:
            invocation = healthy(name)
            logs = subprocess.check_output(
                [
                    "journalctl",
                    "-q",
                    "--no-pager",
                    "-o",
                    "cat",
                    "_SYSTEMD_INVOCATION_ID=" + invocation,
                ],
                timeout=30,
            )
            if b"ready" in logs.splitlines():
                break
            require(time.monotonic() < deadline, f"no ready signal: {name}")
            time.sleep(3)
    if streams:
        time.sleep(15)
        for name in streams:
            healthy(name)


def state_of_timer(name):
    state = show(
        name, "UnitFileState,ActiveState,FragmentPath,Transient,DropInPaths,NeedDaemonReload"
    )
    require(
        state.get("FragmentPath") == str(SYSTEM / name)
        and not state.get("DropInPaths")
        and state.get("Transient") == "no"
        and state.get("NeedDaemonReload") == "no",
        f"unknown timer source: {name}",
    )
    require(
        state.get("UnitFileState") in {"enabled", "disabled"}
        and state.get("ActiveState") in {"active", "inactive"},
        f"unmanaged timer: {name}",
    )
    return state["UnitFileState"], state["ActiveState"]


def batches_idle(timers):
    for name in timers:
        idle(name.removesuffix(".timer") + ".service")


def deploy(stage, args):
    release = ROOT / "releases" / args.name
    current = ROOT / "current"
    require(not current.exists() or current.is_symlink(), "current must be a symlink")
    previous = current.resolve(strict=True) if current.is_symlink() else None
    require(not previous or previous.parent == release.parent, "unknown current path")
    require(not release.is_symlink(), "unexpected release symlink")
    if release.exists():
        require(manifest(release) == manifest(stage), "release name reused with different contents")
    source = stage / "infra/systemd"
    streams = [args.unit.replace("@.", f"@{name}.") for name in args.streams]
    timers = [f"tmi-spark-batch@{job}.timer" for job in args.batches]
    base = [args.unit, "tmi-spark-batch@.service", *timers]
    files = {name: (source / name).read_bytes() for name in base}
    mode = inspect(source)
    print("Search timers:", mode, "-> current", flush=True)
    # 기존 예약은 enabled/active를 유지한다. 업그레이드에서 새 일반 예약은 설치만 한다.
    before = {}
    new = []
    pending = set()
    listed = timer_names()
    for name in base:
        old = existing(SYSTEM / name)
        if old is not None:
            require(
                previous and old == existing(previous / "infra/systemd" / name),
                f"unrecognized local change: {name}",
            )
            if name in timers:
                before[name] = state_of_timer(name)
        elif name in timers:
            require(name not in listed, f"unexpected timer owner: {name}")
            require(not (STAMPS / ("stamp-" + name)).exists(), f"stale persistent timer: {name}")
            new.append(name)
            if previous is not None:
                pending.add(name)
    if pending:
        print("Install without activation: " + ", ".join(sorted(pending)), flush=True)
    if mode == "fresh":
        files.update({name: (source / name).read_bytes() for name in [TEMPLATE, *sorted(TIMERS)]})
        new.extend(sorted(TIMERS))
    elif mode == "legacy":
        files.update(overrides())
    snapshot = {name: existing(SYSTEM / name) for name in files}
    changed = [name for name in files if snapshot[name] != files[name]]
    states = {name: stream_state(name) if previous else (False, False) for name in streams}
    if previous == release and not changed:
        for name in streams:
            require(states[name] == (True, True), f"check existing stream: {name}")
            healthy(name)
        print("Same release and schedules already installed")
        return
    with batch_lock(previous is None):
        window()
        batches_idle(before)
    if args.check:
        print("Preflight OK. No activation.")
        return

    prepare_lock()
    if not release.exists():
        stage.rename(release)
    source = release / "infra/systemd"
    touched = []
    started = []
    original_live = [name for name in streams if states[name][1]]

    def write(names):
        for name in names:
            require(existing(SYSTEM / name) == snapshot[name], f"changed during install: {name}")
            touched.append(name)
            replace(SYSTEM / name, files[name])

    try:
        for name in original_live:
            ctl("stop", name)
        with batch_lock(previous is None):
            window()
            batches_idle(before)
            write(n for n in changed if n in base)
            link(release)
            ctl("daemon-reload")
        for name in streams:
            if show(name, "ActiveState").get("ActiveState") == "failed":
                ctl("reset-failed", name)
            ctl("enable", name)
            ctl("start", name)
        steady(streams)

        # 긴 준비 시간에는 기존 타이머가 그대로 돈다. 이관 직전 다시 비교한다.
        require(inspect(source) == mode, "search mappings changed during install")
        with batch_lock(previous is None):
            start = window()
            batches_idle(timers)
            if mode != "fresh":
                batches_idle(TIMERS)
            write(n for n in changed if n not in base)
            ctl("daemon-reload")
            expect = "converted" if mode in {"legacy", "converted"} else "official"
            mapping(expect, activating=mode == "fresh")
            window()
            for name in new:
                if name in timers:
                    require(
                        state_of_timer(name) == ("disabled", "inactive"),
                        f"timer already on: {name}",
                    )
                    require(not (STAMPS / ("stamp-" + name)).exists(), f"stamp changed: {name}")
                if name in pending:
                    continue
                started.append(name)
                ctl("enable", "--now", name)
            require(inspect(source) == expect, "incomplete cutover")
            for name in timers:
                require(
                    state_of_timer(name)
                    == before.get(
                        name, ("disabled", "inactive") if name in pending else ("enabled", "active")
                    ),
                    f"timer state changed: {name}",
                )
            require(time.monotonic() - start < 90, "cutover took too long")
            window()
        for name in streams:
            healthy(name)
    except BaseException:
        # 이전 릴리스의 파일 목록만으로 활성 상태를 추정하거나 옛 예약을 재시작하지 않는다.
        errors = []

        def restore(action, *values):
            try:
                action(*values)
            except (OSError, RuntimeError, ValueError, subprocess.SubprocessError):
                errors.append(str(values[0]) if values else action.__name__)

        for name in reversed(started):
            try:
                last = show(name, "LastTriggerUSec").get("LastTriggerUSec", "")
            except subprocess.SubprocessError:
                last = "unknown"
                errors.append(name)
            try:
                ctl("stop", name)
                stamp = STAMPS / ("stamp-" + name)
                if name in timers and stamp.exists():
                    # 설치 전 없었고 한 번도 실행되지 않은 타이머가 만든 빈 파일만 되돌린다.
                    state = show(name, "LastTriggerUSec,ActiveState")
                    require(
                        last in ("", "n/a")
                        and state.get("ActiveState") == "inactive"
                        and state.get("LastTriggerUSec", "") in ("", "n/a")
                        and existing(stamp) == b"",
                        f"inspect stamp: {name}",
                    )
                    stamp.unlink()
            except (OSError, RuntimeError, ValueError, subprocess.SubprocessError):
                errors.append(name)
            restore(ctl, "disable", name)
        for name in streams:
            if (SYSTEM / args.unit).exists():
                restore(ctl, "stop", name)
                if not states[name][0]:
                    restore(ctl, "disable", name)
        restore(link, previous)
        for name in reversed(touched):
            restore(replace, SYSTEM / name, snapshot[name])
        restore(ctl, "daemon-reload")
        for name in original_live:
            restore(ctl, "start", name)
        restore(steady, original_live)
        try:
            require(inspect(source) == mode, "rollback mode changed")
            for name in streams:
                if previous:
                    require(stream_state(name) == states[name], f"stream restore failed: {name}")
        except (OSError, RuntimeError, ValueError, subprocess.SubprocessError):
            errors.append("post-restore verification")
        for name, state in before.items():
            try:
                if state_of_timer(name) != state:
                    errors.append(name)
            except (OSError, RuntimeError, ValueError, subprocess.SubprocessError):
                errors.append(name)
        require(not errors, f"rollback incomplete: {errors}")
        print("Previous release and schedules restored", file=sys.stderr)
        raise


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("name")
    parser.add_argument("unit")
    parser.add_argument("--streams", nargs="+", required=True)
    parser.add_argument("--batches", nargs="+", required=True)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    signal.signal(signal.SIGHUP, signal.default_int_handler)
    deploy(Path(__file__).resolve().parents[2], args)


if __name__ == "__main__":
    main()
