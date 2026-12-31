"""실제 설치 절차를 임시 파일 트리와 메모리 systemd로 실행한다. 외부 서비스는 호출하지 않는다."""

import fcntl
import hashlib
import importlib.util
import os
import shutil
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
UNITS = ROOT / "infra/systemd"
STREAMS = ["usage_hourly", "abuse_watch", "post_surge", "user_interest_live"]
BATCHES = [p.stem.split("@")[1] for p in sorted(UNITS.glob("tmi-spark-batch@*.timer"))]
RANK = "tmi-search-batch@rank_recent"


class Gateway(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        base = Path(folder.name).resolve()
        spec = importlib.util.spec_from_file_location("spark_install", UNITS / "spark_install.py")
        self.app = app = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(app)
        app.SYSTEM = base / "units"
        app.SYSTEM.mkdir()
        app.ROOT = base / "opt"
        (app.ROOT / "releases").mkdir(parents=True)
        app.LEGACY = app.ROOT / "search-f8150c4"
        app.LOCK = base / "state/batch.lock"
        app.STAMPS = base / "stamps"
        app.STAMPS.mkdir()
        self.current = app.ROOT / "current"
        self.args = SimpleNamespace(
            streams=STREAMS, unit="tmi-spark-cluster@.service", batches=BATCHES, check=False
        )
        self.extra = {}
        self.enabled = set()
        self.active = set()
        self.changes = []
        self.fail = None
        self.tick = datetime(2026, 12, 30, 16, 20, tzinfo=app.KST)
        app.datetime = SimpleNamespace(now=lambda zone: self.tick)
        app.ctl = self.ctl
        app.time = SimpleNamespace(monotonic=lambda: 1, sleep=lambda _: None)
        app.pwd = SimpleNamespace(
            getpwnam=lambda _: SimpleNamespace(pw_uid=os.getuid(), pw_gid=os.getgid())
        )
        mock = patch("subprocess.check_output", return_value=b"ready\n")
        self.logs = mock.start()
        self.addCleanup(mock.stop)

    def stage(self):
        stage = self.app.ROOT / "releases/.incoming"
        shutil.copytree(
            UNITS, stage / "infra/systemd", ignore=shutil.ignore_patterns("__pycache__")
        )
        self.addCleanup(shutil.rmtree, stage, True)
        return stage

    def run_install(self, name="v1"):
        self.args.name = name
        folder = self.stage()
        try:
            self.app.deploy(folder, self.args)
        finally:
            if folder.exists():
                shutil.rmtree(folder)

    def props(self, name):
        a = self.app
        active = name in self.active
        state = {
            "ActiveState": "active" if active else "inactive",
            "SubState": "dead",
            "Job": "",
            "NeedDaemonReload": "no",
            "DropInPaths": "",
            "Transient": "no",
            "UnitFileState": "enabled" if name in self.enabled else "disabled",
            "FragmentPath": str(a.SYSTEM / name),
            "InvocationID": "this-start",
            "NRestarts": "0",
        }
        if name.endswith(".timer"):
            state.update(
                Triggers=name.removesuffix(".timer") + ".service",
                LastTriggerUSec="",
                NextElapseUSecRealtime="next" if active else "",
                SubState="waiting" if active else "dead",
            )
            if name in a.TIMERS:
                slot = name.split("@")[1].split(".")[0]
                state.update(
                    Persistent="no",
                    TimersCalendar="{ OnCalendar=*-*-* "
                    + a.SLOTS[slot]
                    + ":00 Asia/Seoul ; next_elapse=n/a }",
                )
        elif name.startswith(a.PREFIX) or name == a.LAKE:
            lake = name == a.LAKE
            template = "tmi-spark-batch@.service" if lake else a.TEMPLATE
            drops = [a.LEGACY_LAKE, a.LAKE_OVERRIDE] if lake else [a.OVERRIDE]
            old = (a.SYSTEM / a.LEGACY_LAKE).is_file() and not (a.SYSTEM / drops[-1]).exists()
            cmd = (
                a.RUNNER if lake else "/bin/bash scheduled.sh" if old else a.RUNNER + " --scheduled"
            )
            state.update(
                FragmentPath=str(a.SYSTEM / template),
                WorkingDirectory=str(a.LEGACY if old else self.current),
                Restart="on-failure" if lake else "no",
                DropInPaths=" ".join(str(a.SYSTEM / f) for f in drops if (a.SYSTEM / f).is_file()),
                ExecStart="{ argv[]=" + cmd + " " + name.split("@")[1].split(".")[0] + " ; }",
            )
        state.update(self.extra.get(name, {}))
        return state

    def ctl(self, cmd, *values):
        if cmd in {"list-units", "list-unit-files"}:
            names = {p.name for p in self.app.SYSTEM.glob("*.timer")}
            names.update(n for n in self.extra if n.endswith(".timer") and n.startswith("other"))
            return "\n".join(sorted(names))
        name = values[-1] if values else ""
        if cmd == "show":
            name, _, fields = values
            return "\n".join(
                k + "=" + v for k, v in self.props(name).items() if k in fields.split(",")
            )
        self.changes.append((cmd, name))
        if cmd == "enable":
            self.enabled.add(name)
            if "--now" in values:
                self.active.add(name)
                if name.startswith("tmi-spark-batch@"):
                    (self.app.STAMPS / ("stamp-" + name)).touch()
        elif cmd == "disable":
            self.enabled.discard(name)
        elif cmd == "start":
            self.active.add(name)
        elif cmd == "stop":
            self.active.discard(name)
        elif cmd not in ("daemon-reload", "reset-failed"):
            raise AssertionError(cmd)
        if (cmd, name) == self.fail:
            self.fail = None
            raise RuntimeError("injected failure")
        return ""

    def legacy(self):
        a = self.app
        first = self.stage()
        old = first.with_name("old")
        first.rename(old)
        self.current.symlink_to(old)
        a.prepare_lock()
        a.LEGACY.mkdir()
        a.KNOWN = {}
        for path in (
            a.LEGACY / "scheduled.sh",
            a.LEGACY / "gates.py",
            a.SYSTEM / a.TEMPLATE,
            a.SYSTEM / a.LEGACY_LAKE,
        ):
            path.parent.mkdir(exist_ok=True)
            path.write_bytes(b"legacy")
            a.KNOWN[path] = hashlib.sha256(path.read_bytes()).hexdigest()
        for path in UNITS.glob("tmi-spark-*"):
            if path.name in (
                "tmi-spark-batch@member_retention.timer",
                "tmi-spark-batch@creator_weekly.timer",
            ):
                continue
            shutil.copyfile(path, a.SYSTEM / path.name)
        for name in a.TIMERS:
            shutil.copyfile(UNITS / name, a.SYSTEM / name)
        self.enabled.update(p.name for p in a.SYSTEM.glob("*.timer"))
        self.enabled.update("tmi-spark-cluster@" + s + ".service" for s in STREAMS)
        self.active.update(self.enabled)

    def test_clean_install_twice_and_next_release(self):
        self.run_install()
        self.assertEqual(self.active, self.enabled)
        self.assertEqual(sum(n.endswith(".timer") for n in self.active), len(BATCHES) + 7)
        self.assertTrue(self.app.LOCK.exists())
        self.changes.clear()
        self.run_install()
        self.assertEqual(self.changes, [])
        self.run_install("v2")
        self.assertEqual(self.current.resolve().name, "v2")
        self.assertFalse([n for _, n in self.changes if n.endswith(".timer")])

    def test_legacy_migrates_without_rearming_or_deleting(self):
        self.legacy()
        a = self.app
        self.run_install()
        self.assertTrue(all(p.exists() for p in a.KNOWN))
        self.assertEqual(a.inspect(UNITS), "converted")
        self.assertFalse([n for _, n in self.changes if n in a.TIMERS])
        self.assertTrue(self.active.issuperset(a.TIMERS))
        shutil.rmtree(a.LEGACY)
        self.run_install()
        self.run_install("v2")
        self.assertEqual(a.inspect(UNITS), "converted")

    def test_upgrade_installs_new_general_timers_without_enabling(self):
        self.legacy()
        live_jobs = {
            "ad_mart",
            "content_hourly",
            "db_daily",
            "feed_daily",
            "feed_ranking",
            "lake_daily",
            "members_daily",
            "trend_daily",
            "usage_daily",
        }
        # The 9 general + 7 search timers are the deployed baseline.
        new = {f"tmi-spark-batch@{job}.timer" for job in BATCHES if job not in live_jobs}
        assert {
            f"tmi-spark-batch@{job}.timer"
            for job in ("member_retention", "creator_weekly", "safety_daily")
        } <= new
        for name in new:
            (self.app.SYSTEM / name).unlink(missing_ok=True)
            self.enabled.discard(name)
            self.active.discard(name)
        before_active = self.active.copy()
        before_enabled = self.enabled.copy()
        self.assertEqual(sum(n.endswith(".timer") for n in before_active), 16)

        self.run_install()
        assert self.active == before_active
        assert self.enabled == before_enabled
        for name in new:
            self.assertTrue((self.app.SYSTEM / name).is_file())
            self.assertFalse((self.app.STAMPS / ("stamp-" + name)).exists())
        self.changes.clear()
        self.run_install()
        self.assertFalse(self.changes)
        self.run_install("v2")
        assert self.active == before_active
        assert self.enabled == before_enabled

    def test_same_name_different_archive(self):
        self.run_install()
        (self.current / "extra").write_text("unexpected")
        self.changes.clear()
        with self.assertRaisesRegex(RuntimeError, "different contents"):
            self.run_install()
        self.assertFalse(self.changes)

    def test_legacy_unrecognized_changes(self):
        self.legacy()
        (self.app.LEGACY / "scheduled.sh").write_text("changed")
        with self.assertRaisesRegex(RuntimeError, "unknown #509"):
            self.run_install()
        self.assertFalse(self.changes)

    def test_dry_run(self):
        self.legacy()
        self.args.check = True
        self.run_install()
        self.assertFalse(self.changes)
        self.assertEqual(self.current.resolve().name, "old")

    def test_alias_duplicate_and_wrong_mode(self):
        self.legacy()
        self.extra["other.timer"] = {
            "TimersCalendar": "{ OnCalendar=*-*-* *:02:00 Asia/Seoul ; next_elapse=n/a }"
        }
        for recent in ("--recent 2", "--recent=2", "--recent 3"):
            self.extra["other.service"] = {
                "ExecStart": "bash run_batch.sh search_rank_hourly " + recent
            }
            with self.assertRaisesRegex(RuntimeError, "rank_recent recent [23], same clock=True"):
                self.run_install()
        self.extra["other.service"] = {
            "ExecStart": "spark-submit search_rank_hourly.py --date yesterday"
        }
        with self.assertRaisesRegex(RuntimeError, "search_rank_hourly date, same clock=False"):
            self.run_install()
        self.assertFalse(self.changes)

    def test_busy_retry_queued_and_drift(self):
        self.legacy()
        for changes in [
            {"ActiveState": "activating", "SubState": "start"},
            {"ActiveState": "activating", "SubState": "auto-restart"},
            {"Job": "42"},
            {"WorkingDirectory": "/unexpected"},
            {"ExecStart": "{ argv[]=/bin/bash scheduled.sh search_rank_hourly ; }"},
            {"DropInPaths": "/other.conf"},
        ]:
            self.extra[RANK + ".service"] = changes
            with self.subTest(changes=changes), self.assertRaises(RuntimeError):
                self.run_install()
        self.assertFalse(self.changes)

    def test_lock_held(self):
        self.legacy()
        with self.app.LOCK.open() as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            with self.assertRaises(BlockingIOError):
                self.run_install()
        self.assertFalse(self.changes)

    def test_persistent_or_extra_trigger_never_armed(self):
        for field in (
            {"Persistent": "yes"},
            {"TimersMonotonic": "OnActiveSec=1"},
            {"DropInPaths": "/other.conf"},
        ):
            self.extra[RANK + ".timer"] = field
            with self.assertRaisesRegex(RuntimeError, "timer mismatch"):
                self.run_install()
            self.assertFalse(self.current.exists())
            self.assertFalse(self.active)
            self.assertFalse([n for _, n in self.changes if n.endswith(".timer")])

    def test_fail_halfway_and_reinstall(self):
        self.fail = ("enable", RANK + ".timer")
        with self.assertRaisesRegex(RuntimeError, "injected"):
            self.run_install()
        self.assertFalse(self.active or self.enabled or self.current.exists())
        self.assertFalse(list(self.app.STAMPS.iterdir()))
        self.run_install()
        self.assertTrue(self.active.issuperset(self.app.TIMERS))

    def test_upgrade_failure_restores_disabled_and_absent_timers(self):
        self.legacy()
        timer = "tmi-spark-batch@ad_mart.timer"
        self.enabled.remove(timer)
        self.active.remove(timer)
        old = self.active.copy()
        absent = "tmi-spark-batch@member_retention.timer"
        self.assertFalse((self.app.SYSTEM / absent).exists())
        self.fail = ("daemon-reload", "")
        with self.assertRaisesRegex(RuntimeError, "injected"):
            self.run_install()
        self.assertEqual(self.active, old)
        self.assertEqual(self.enabled, old)
        self.assertEqual(self.current.resolve().name, "old")
        self.assertEqual(self.app.inspect(UNITS), "legacy")
        self.assertFalse((self.app.SYSTEM / absent).exists())
        self.assertFalse((self.app.STAMPS / ("stamp-" + absent)).exists())
        self.assertFalse([n for _, n in self.changes if n in self.app.TIMERS])

    def test_ready_fails_and_rolls_back(self):
        self.legacy()
        self.logs.side_effect = [RuntimeError("no ready"), *[b"ready\n"] * len(STREAMS)]
        with self.assertRaisesRegex(RuntimeError, "no ready"):
            self.run_install()
        self.assertEqual(self.current.resolve().name, "old")
        self.assertEqual(self.app.inspect(UNITS), "legacy")

    def test_clock_crosses_during_steady(self):
        self.legacy()

        def cross(streams):
            self.tick = self.tick.replace(hour=17, minute=2)

        self.app.steady = cross
        with self.assertRaisesRegex(RuntimeError, "near schedule"):
            self.run_install()
        self.assertFalse([n for _, n in self.changes if n in self.app.TIMERS])
        self.assertEqual(self.current.resolve().name, "old")

    def test_partial_set_is_not_adopted(self):
        self.legacy()
        (self.app.SYSTEM / (RANK + ".timer")).unlink()
        with self.assertRaisesRegex(RuntimeError, "partial search"):
            self.run_install()
        self.assertFalse(self.changes)

    def test_pending_base_job_is_not_restarted(self):
        self.legacy()
        self.extra["tmi-spark-batch@content_hourly.service"] = {
            "ActiveState": "activating",
            "SubState": "auto-restart",
        }
        with self.assertRaisesRegex(RuntimeError, "retry pending"):
            self.run_install()
        self.assertFalse(self.changes)

    def test_stale_stamp_not_activated(self):
        stamp = self.app.STAMPS / "stamp-tmi-spark-batch@content_hourly.timer"
        stamp.touch()
        with self.assertRaisesRegex(RuntimeError, "stale persistent"):
            self.run_install()
        self.assertTrue(stamp.exists())
        self.assertFalse(self.changes)

    def test_upgrade_failure_keeps_previous_timers_and_release(self):
        self.run_install()
        self.changes.clear()
        self.fail = ("start", "tmi-spark-cluster@post_surge.service")
        with self.assertRaisesRegex(RuntimeError, "injected"):
            self.run_install("v2")
        self.assertEqual(self.current.resolve().name, "v1")
        self.assertEqual(self.app.inspect(UNITS), "official")
        self.assertFalse([n for _, n in self.changes if n.endswith(".timer")])
        self.run_install("v2")
        self.assertEqual(self.current.resolve().name, "v2")
