"""release_version.py 단위 테스트: python -m unittest discover -s scripts -p "test_*.py" """

import unittest
from pathlib import Path

from release_version import README, check_labels, check_readme, next_version


class CheckLabelsTest(unittest.TestCase):
    def test_full_deploy_passes(self):
        labels = ["deploy: backend", "deploy: frontend", "deploy: green", "release: minor"]
        self.assertEqual(check_labels(labels, "develop"), [])

    def test_docs_only_release_needs_no_slot(self):
        self.assertEqual(check_labels(["release: patch"], "develop"), [])

    def test_target_without_slot_fails(self):
        self.assertEqual(len(check_labels(["deploy: backend", "release: patch"], "develop")), 1)

    def test_both_slots_fail(self):
        labels = ["deploy: backend", "deploy: blue", "deploy: green", "release: patch"]
        self.assertEqual(len(check_labels(labels, "develop")), 1)

    def test_slot_without_target_fails(self):
        self.assertEqual(len(check_labels(["deploy: blue", "release: patch"], "develop")), 1)

    def test_missing_or_double_release_fails(self):
        self.assertEqual(len(check_labels([], "develop")), 1)
        self.assertEqual(len(check_labels(["release: patch", "release: minor"], "develop")), 1)

    def test_non_develop_head_fails(self):
        self.assertEqual(len(check_labels(["release: patch"], "feat/x")), 1)


class NextVersionTest(unittest.TestCase):
    def test_first_release(self):
        self.assertEqual(next_version([], ["release: minor"]), "v0.1.0")

    def test_bumps_from_highest_tag(self):
        tags = ["v0.1.0", "v0.10.2", "v0.9.9", "not-a-tag"]
        self.assertEqual(next_version(tags, ["release: patch"]), "v0.10.3")
        self.assertEqual(next_version(tags, ["release: minor"]), "v0.11.0")
        self.assertEqual(next_version(tags, ["release: major"]), "v1.0.0")

    def test_requires_one_release_label(self):
        with self.assertRaises(ValueError):
            next_version(["v0.1.0"], ["deploy: blue"])


class CheckReadmeTest(unittest.TestCase):
    LINE = "# TMI\n\n> [{0}](https://github.com/o/r/releases/tag/{1}) 기준 · 2026-12-28\n> 바뀐 내용\n"

    def test_same_version_passes(self):
        self.assertEqual(check_readme(self.LINE.format("v0.18.0", "v0.18.0"), "v0.18.0"), [])

    def test_old_version_or_link_fails(self):
        for name, link in (("v0.17.0", "v0.17.0"), ("v0.18.0", "v0.17.0"), ("v0.17.0", "v0.18.0")):
            self.assertEqual(len(check_readme(self.LINE.format(name, link), "v0.18.0")), 1)

    def test_missing_line_fails(self):
        self.assertEqual(len(check_readme("# TMI\n", "v0.18.0")), 1)

    def test_repository_readme_has_the_line(self):
        readme = Path(__file__).resolve().parents[1] / "README.md"
        self.assertIsNotNone(README.search(readme.read_text(encoding="utf-8")))


if __name__ == "__main__":
    unittest.main()
