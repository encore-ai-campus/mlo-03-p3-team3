"""deploy_slot.py 단위 테스트: python -m unittest discover -s scripts -p "test_*.py" """

import unittest
from datetime import datetime

from deploy_slot import choose, screen_slot


def pr(at: str, *labels: str) -> dict:
    return {"mergedAt": f"2026-12-31T{at}Z", "labels": [{"name": f"deploy: {x}"} for x in labels]}


MERGED = [
    pr("10:18:04", "frontend", "green"),
    pr("10:08:12", "frontend", "backend", "blue"),
    pr("09:56:00", "backend", "green"),
]
BOTH = ["deploy: frontend", "deploy: backend"]


class ScreenSlotTest(unittest.TestCase):
    def slot(self, at: str) -> str | None:
        return screen_slot(datetime.fromisoformat(f"2026-12-31T{at}+00:00"), MERGED)

    def test_last_deploy_is_serving(self):
        self.assertEqual(self.slot("10:18:46"), "green")

    def test_failed_or_rolled_back_deploy_is_ignored(self):
        self.assertEqual(self.slot("10:08:53"), "blue")

    def test_api_only_deploy_does_not_count(self):
        self.assertIsNone(self.slot("09:57:00"))


class ChooseTest(unittest.TestCase):
    def test_each_target_goes_to_its_standby(self):
        now = {"backend": "blue", "frontend": "green"}
        self.assertEqual(choose(["deploy: backend"], now), "green")
        self.assertEqual(choose(["deploy: frontend"], now), "blue")

    def test_both_need_the_same_standby(self):
        self.assertEqual(choose(BOTH, {"backend": "green", "frontend": "green"}), "blue")
        with self.assertRaisesRegex(ValueError, "하나만 남겨"):
            choose(BOTH, {"backend": "blue", "frontend": "green"})

    def test_unknown_or_no_target_leaves_the_label(self):
        self.assertIsNone(choose(["release: patch"], {"backend": "blue", "frontend": "blue"}))
        self.assertIsNone(choose(BOTH, {"backend": None, "frontend": "blue"}))


if __name__ == "__main__":
    unittest.main()
