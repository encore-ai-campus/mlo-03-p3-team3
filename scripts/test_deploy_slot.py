"""deploy_slot.py 단위 테스트: python -m unittest discover -s scripts -p "test_*.py" """

import unittest

from deploy_slot import choose, last_deploy


def pr(number: int, at: str, *labels: str) -> dict:
    names = [{"name": f"deploy: {x}"} for x in labels]
    return {"number": number, "mergedAt": f"2026-12-31T{at}Z", "labels": names}


MERGED = [
    pr(690, "10:18:04", "frontend", "green"),
    pr(684, "10:08:12", "frontend", "backend", "blue"),
    pr(682, "09:56:00", "backend", "green"),
]
BOTH = ["deploy: frontend", "deploy: backend"]


class LastDeployTest(unittest.TestCase):
    def test_each_target_reads_its_own_last_deploy(self):
        self.assertEqual(last_deploy("frontend", MERGED), ("green", 690))
        self.assertEqual(last_deploy("backend", MERGED), ("blue", 684))

    def test_order_of_the_list_does_not_matter(self):
        self.assertEqual(last_deploy("backend", MERGED[::-1]), ("blue", 684))

    def test_deploy_without_a_slot_label_is_ignored(self):
        failed = pr(700, "11:00:00", "frontend")
        self.assertEqual(last_deploy("frontend", [failed, *MERGED]), ("green", 690))

    def test_no_history(self):
        self.assertIsNone(last_deploy("backend", [pr(610, "00:02:24")]))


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
