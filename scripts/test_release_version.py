"""release_version.py 단위 테스트: python -m unittest discover -s scripts -p "test_*.py" """

import unittest

from release_version import check_labels, next_version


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


if __name__ == "__main__":
    unittest.main()
