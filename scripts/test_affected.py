import tempfile
import unittest
from pathlib import Path

import affected

T = affected.TESTS


class BackendTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        for path, text in {
            "data-pipelines/transforms/lake.py": "TOPICS = ()\n",
            "data-pipelines/transforms/ad_mart.py": "from lake import TOPICS\n",
            "data-pipelines/transforms/alone.py": "# lake를 설명만 한다\n",
            "infra/kafka/topics.sh": "echo\n",
            "simulation/live/live.py": "import words\n",
            "simulation/live/words.py": "",
            T + "ads/test_mart.py": "import ad_mart as mart\n",
            T + "events/test_alone.py": "import alone\n",
            T + "events/test_all.py": 'x = (ROOT / "data-pipelines/transforms").glob("*.py")\n',
            T + "events/test_topics.py": 'open("infra/kafka/topics.sh")\n',
            T + "events/test_live.py": 'live = importlib.import_module("live")\n',
            T + "events/test_more.py": "from tests.events.test_live import live\n",
            T + "events/test_book.py": 'open("docs/data/book.md")\n',
        }.items():
            (self.root / path).parent.mkdir(parents=True, exist_ok=True)
            (self.root / path).write_text(text, encoding="utf-8")

    def pick(self, *changed):
        found = affected.backend(list(changed), self.root)
        return found if found is None else {Path(path).stem for path in found}

    def test_code_that_uses_the_changed_file_is_followed(self):
        self.assertEqual(self.pick("data-pipelines/transforms/lake.py"), {"test_mart", "test_all"})
        self.assertEqual(
            self.pick("data-pipelines/transforms/alone.py"), {"test_alone", "test_all"}
        )
        self.assertEqual(self.pick("simulation/live/words.py"), {"test_live", "test_more"})

    def test_deleted_and_new_files_are_found_by_name_or_folder(self):
        self.assertEqual(self.pick("infra/kafka/gone.sh"), {"test_topics"})
        self.assertEqual(self.pick("data-pipelines/transforms/new.py"), {"test_all"})

    def test_documents_run_only_the_tests_that_read_them(self):
        self.assertEqual(self.pick("docs/data/book.md"), {"test_book"})
        self.assertEqual(self.pick("README.md", "meetings/a.md"), set())

    def test_a_changed_test_runs_with_those_that_import_it(self):
        self.assertEqual(self.pick(T + "events/test_live.py"), {"test_live", "test_more"})

    def test_shared_or_unknown_places_run_everything(self):
        for path in (
            "services/sns/backend/tmi_sns/main.py",
            "contracts/events/a.json",
            "database/schema/install.sql",
            T + "conftest.py",
            "tests/backend/requirements.txt",
            ".github/workflows/ci.yml",
            "scripts/verify.py",
            "새 폴더/a.txt",
        ):
            self.assertIsNone(self.pick("README.md", path), path)

    def test_screens(self):
        self.assertEqual(self.pick("services/sns/frontend/src/App.vue"), set())
        self.assertEqual(affected.frontend(["services/sns/frontend/src/App.vue"]), ["sns"])
        self.assertEqual(affected.frontend(["docs/a.md"]), [])
        self.assertEqual(affected.frontend(["scripts/verify.py"]), list(affected.SERVICES))


if __name__ == "__main__":
    unittest.main()
