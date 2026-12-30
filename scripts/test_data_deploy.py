"""data_deploy.py 단위 테스트. 바뀐 파일은 임시 저장소에서 실제 git으로 확인한다."""

import io
import subprocess
import tarfile
import tempfile
import unittest
from contextlib import redirect_stderr
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

import data_deploy as deploy

REPO = deploy.ROOT


def at(text: str) -> datetime:
    return datetime.fromisoformat(text).replace(tzinfo=deploy.KST)


class DecideTest(unittest.TestCase):
    def setUp(self):
        found = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(found.cleanup)
        self.root = Path(found.name)
        hold = self.root / "hold.txt"
        hold.write_text("2027-01-01T00:00 2027-01-05T00:00 가상 사용자\n", encoding="utf-8")
        for name, value in (("ROOT", self.root), ("HOLD", hold)):
            changed = patch.object(deploy, name, value)
            changed.start()
            self.addCleanup(changed.stop)
        self.git("init", "-q")
        self.first = self.commit("README.md")

    def git(self, *args):
        who = ["-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false"]
        done = subprocess.run(
            ["git", *who, *args], cwd=self.root, check=True, capture_output=True, text=True
        )
        return done.stdout.strip()

    def commit(self, path):
        file = self.root / path
        file.parent.mkdir(parents=True, exist_ok=True)
        with file.open("a") as out:
            out.write("x\n")
        self.git("add", path)
        self.git("commit", "-qm", path)
        return self.git("rev-parse", "HEAD")

    def decide(self, target, before, after, now="2026-12-31T12:00"):
        with redirect_stderr(io.StringIO()):
            return deploy.decide(target, before, after, at(now))

    def test_only_related_code_deploys(self):
        kafka = self.commit("data-pipelines/ingestion/kafka/publisher.py")
        self.assertEqual(self.decide("data", self.first, kafka), "deploy")
        self.assertEqual(self.decide("spark", self.first, kafka), "skip")
        batch = self.commit("data-pipelines/transforms/lake.py")
        self.assertEqual(self.decide("data", kafka, batch), "deploy")
        self.assertEqual(self.decide("spark", kafka, batch), "deploy")

    def test_docs_and_tests_do_not_deploy(self):
        self.commit("data-pipelines/transforms/README.md")
        self.commit("data-pipelines/ingestion/mongodb/tests/fake.py")
        last = self.commit("data-pipelines/transforms/test_lake.py")
        self.assertEqual(self.decide("data", self.first, last), "skip")
        self.assertEqual(self.decide("spark", self.first, last), "skip")

    def test_installer_change_deploys(self):
        last = self.commit("infra/jenkins/install_spark.sh")
        self.assertEqual(self.decide("spark", self.first, last), "deploy")
        self.assertEqual(self.decide("data", self.first, last), "skip")

    def test_unknown_previous_commit_deploys(self):
        for before in ("-", "0" * 40):
            self.assertEqual(self.decide("data", before, self.first), "deploy")

    def test_hold_covers_start_but_not_end(self):
        last = self.commit("infra/systemd/a.timer")
        for now, wanted in (
            ("2026-12-31T23:59", "deploy"),
            ("2027-01-01T00:00", "hold"),
            ("2027-01-04T23:59", "hold"),
            ("2027-01-05T00:00", "deploy"),
        ):
            self.assertEqual(self.decide("spark", self.first, last, now), wanted, now)
        self.assertEqual(self.decide("spark", last, last, "2027-01-02T00:00"), "skip")


class FilesTest(unittest.TestCase):
    def test_hold_file_is_readable(self):
        text = deploy.HOLD.read_text(encoding="utf-8")
        self.assertEqual(deploy.held(text, at("2000-01-01T00:00")), "")
        with self.assertRaises(SystemExit):
            deploy.held("2027-01-02T00:00 2027-01-01T00:00 거꾸로", at("2027-01-01T00:00"))

    def test_packages_have_what_installers_need(self):
        head = deploy.git("rev-parse", "HEAD").strip()
        for target, needed in (
            ("data", "data-pipelines/ingestion/kafka/publisher.py"),
            ("spark", "infra/systemd/spark_install.py"),
        ):
            with tempfile.TemporaryDirectory(dir=REPO, prefix=".package-") as folder:
                out = f"{Path(folder).name}/tmi-{target}-1"
                deploy.package(target, head, out)
                files = sorted((REPO / out).iterdir())
                self.assertEqual([p.name for p in files if p.suffix == ".sh"], ["install.sh"])
                (archive,) = [p for p in files if p.name.endswith(".tar.gz")]
                with tarfile.open(archive) as packed:
                    self.assertIn(needed, packed.getnames())


if __name__ == "__main__":
    unittest.main()
