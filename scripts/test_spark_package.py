"""Jenkins가 묶는 두 디렉터리와 별도로 보내는 설치기의 검색 예약 계약을 검사한다."""

import ast
import configparser
import re
import shlex
import shutil
import subprocess
import tarfile
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SYSTEMD = ROOT / "infra/systemd"
CODE = ROOT / "data-pipelines/transforms"
INSTALL = (ROOT / "infra/jenkins/install_spark.sh").read_text("utf-8")
PREFIX = "tmi-search-batch@"
SLOTS = {
    "rank_recent": "*:02",
    "hourly_tags": "*:06",
    "search_daily": "07:16",
    "search_quality_hourly": "07:28",
    "search_rank_hourly": "07:37",
    "search_reformulations_daily": "07:45",
    "keyword_gap_daily": "07:52",
}
STREAMS = {"usage_hourly", "abuse_watch", "post_surge", "user_interest_live"}
BATCHES = {
    "members_daily",
    "content_hourly",
    "trend_daily",
    "lake_daily",
    "usage_daily",
    "db_daily",
    "ad_mart",
    "member_retention",
    "feed_daily",
    "creator_weekly",
    "feed_ranking",
}


def unit(name):
    config = configparser.ConfigParser(interpolation=None)
    config.optionxform = str
    config.read_string((SYSTEMD / name).read_text("utf-8"))
    return config


class SparkPackageTest(unittest.TestCase):
    def jobs(self, name):
        match = re.search(rf"\b{name}=\(([^)]*)\)", INSTALL)
        self.assertIsNotNone(match, name)
        jobs = shlex.split(match[1], comments=True)
        self.assertEqual(len(jobs), len(set(jobs)), f"{name}에 중복된 작업이 있습니다.")
        return set(jobs)

    def assert_packaged(self, path):
        self.assertIn(path.parent, (CODE, SYSTEMD))
        self.assertFalse(path.is_symlink(), path)
        self.assertTrue(path.is_file() and path.stat().st_size > 0, path)

    def test_search_modules_and_package_entry_points(self):
        # rank_recent와 search_rank_hourly는 같은 모듈을 서로 다른 인자로 실행한다.
        names = self.jobs("search")
        self.assertEqual(names, set(SLOTS) - {"rank_recent"})
        for job in names:
            self.assert_packaged(CODE / f"{job}.py")
        for name in ("run_batch.sh", "search_schedule.py", "lake.py"):
            self.assert_packaged(CODE / name)
        self.assert_packaged(SYSTEMD / "spark_install.py")
        self.assertIn("$stage/infra/systemd/spark_install.py", INSTALL)
        self.assertIn("$stage/data-pipelines/transforms", INSTALL)

    def test_builds_spark_archive_and_installer_from_one_commit(self):
        # 운영 저장소의 브랜치나 스테이징 상태를 바꾸지 않는다.
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory)
            for rel in (
                "infra/systemd",
                "data-pipelines/transforms",
                "infra/jenkins",
                "contracts/lake",
            ):
                shutil.copytree(
                    ROOT / rel,
                    repo / rel,
                    ignore=shutil.ignore_patterns("__pycache__", ".env*", "*.pyc"),
                )

            def git(*args):
                return subprocess.check_output(
                    ["git", *args], cwd=repo, text=True
                ).strip()

            git("init", "-q")
            git("add", "infra", "data-pipelines", "contracts")
            git(
                "-c",
                "user.name=fixture",
                "-c",
                "user.email=fixture@example.invalid",
                "-c",
                "commit.gpgsign=false",
                "-c",
                "core.hooksPath=/dev/null",
                "commit",
                "-qm",
                "fixture",
            )
            sha = git("rev-parse", "HEAD")
            (repo / "infra/jenkins/install_spark.sh").write_text("not committed")
            subprocess.run(
                ["bash", "infra/jenkins/package_spark.sh", sha, "package"],
                cwd=repo,
                check=True,
                capture_output=True,
            )
            folder = repo / "package"
            self.assertEqual((folder / f"install_spark-{sha}.sh").read_text(), INSTALL)
            with tarfile.open(folder / f"{sha}.tar.gz") as archive:
                names = set(archive.getnames())
                self.assertTrue(all(not item.issym() for item in archive))
            for path in [
                *SYSTEMD.glob("tmi-*.timer"),
                *CODE.glob("*.py"),
                CODE / "run_batch.sh",
            ]:
                self.assertIn(path.relative_to(ROOT).as_posix(), names)
            self.assertIn("infra/systemd/spark_install.py", names)
            # 배포본의 hive_catalog가 같은 커밋의 표 목록(transforms/../../contracts)을 찾는다.
            self.assertIn("contracts/lake/tables.json", names)
            self.assertNotIn("infra/jenkins/install_spark.sh", names)

    def test_installer_checks_the_same_seven_slots(self):
        # Linux 전용 설치기를 실행하지 않고 예약 이름과 시각을 직접 대조한다.
        tree = ast.parse((SYSTEMD / "spark_install.py").read_text("utf-8"))
        slots = [
            ast.literal_eval(node.value)
            for node in tree.body
            if isinstance(node, ast.Assign)
            and any(
                isinstance(key, ast.Name) and key.id == "SLOTS" for key in node.targets
            )
        ]
        self.assertEqual(slots, [SLOTS])

    def test_only_one_timer_for_each_search_slot(self):
        expected = {f"{PREFIX}{job}.timer" for job in SLOTS}
        self.assertEqual({p.name for p in SYSTEMD.glob(f"{PREFIX}*.timer")}, expected)
        for job, clock in SLOTS.items():
            with self.subTest(job=job):
                name = f"{PREFIX}{job}.timer"
                self.assert_packaged(SYSTEMD / name)
                config = unit(name)
                timer = config["Timer"]
                self.assertEqual(timer["OnCalendar"], f"*-*-* {clock}:00 Asia/Seoul")
                self.assertEqual(timer["Unit"], f"{PREFIX}{job}.service")
                self.assertEqual(timer["Persistent"], "false")
                self.assertEqual(config["Install"]["WantedBy"], "timers.target")
                self.assertEqual(
                    {k for k in timer if k.startswith("On")}, {"OnCalendar"}
                )

    def test_service_runs_scheduled_mode_from_current_release(self):
        self.assert_packaged(SYSTEMD / f"{PREFIX}.service")
        service = unit(f"{PREFIX}.service")["Service"]
        self.assertEqual(service["Type"], "oneshot")
        self.assertEqual(service["Restart"], "no")
        self.assertEqual(service["WorkingDirectory"], "/opt/tmi-spark/current")
        self.assertEqual(
            service["ExecStart"],
            "/bin/bash data-pipelines/transforms/run_batch.sh --scheduled %i",
        )

    def test_existing_streams_and_batches_keep_their_files_and_schedules(self):
        streams, batches = self.jobs("streams"), self.jobs("batches")
        self.assertLessEqual(STREAMS, streams)
        self.assertLessEqual(BATCHES, batches)
        self.assertTrue((streams | batches).isdisjoint(SLOTS))
        self.assert_packaged(SYSTEMD / "tmi-spark-cluster@.service")
        self.assert_packaged(SYSTEMD / "tmi-spark-batch@.service")
        for name in streams | batches:
            self.assert_packaged(CODE / f"{name}.py")
        for name in batches:
            self.assert_packaged(SYSTEMD / f"tmi-spark-batch@{name}.timer")


if __name__ == "__main__":
    unittest.main()
