import unittest

import verify_lake_tables as v

DB = {"tmi.posts", "tmi.users"}


def table(**more):
    return {"row": "한 행", "job": "a", "status": "built", **more}


class LakeTablesTest(unittest.TestCase):
    def assert_error(self, errors, part):
        self.assertTrue(any(part in error for error in errors), errors)

    def test_repository_follows_the_rules(self):
        self.assertEqual(v.validate(), [])

    def test_a_db_table_is_copied_once(self):
        tables = {
            "raw.db_posts": table(source="tmi.posts"),
            "raw.db_post_authors": table(source="tmi.posts"),
        }
        self.assert_error(v.check_registry(tables, DB), "raw.db_posts를 쓰세요")
        tables["raw.db_post_authors"].update(status="retiring", use="raw.db_posts")
        self.assertEqual(v.check_registry(tables, DB), [])

    def test_a_copy_needs_a_real_source_and_prefix(self):
        errors = v.check_registry({"raw.posts": table(source="tmi.nothing")}, DB)
        self.assert_error(errors, "찾을 수 없습니다")
        self.assert_error(errors, "db_로 시작")

    def test_same_period_and_key_is_one_table(self):
        tables = {
            "mart.user_daily": table(key=["dt", "user_id"]),
            "mart.member_daily": table(key=["user_id", "dt"]),
        }
        self.assert_error(v.check_registry(tables, DB), "열을 더하세요")

    def test_retiring_needs_a_replacement_that_stays(self):
        self.assert_error(v.check_registry({"mart.a": table(status="retiring")}, DB), "use")
        tables = {
            "mart.a": table(status="retiring", use="mart.b"),
            "mart.b": table(status="retiring", use="mart.a"),
        }
        self.assert_error(v.check_registry(tables, DB), "없앨 표입니다")

    def test_same_name_twice_is_refused(self):
        with self.assertRaises(ValueError):
            v.json.loads('{"mart.a": {}, "mart.a": {}}', object_pairs_hook=v.once)

    def test_code_writes_only_its_own_registered_tables(self):
        code = """
from lake import CLEAN
OUT = f"{CLEAN}/posts"
COPIES = {"db_posts": 1}
lake.write(frame, OUT, day)
lake.write(frame, "mart/new_daily", day)
lake.read("clean/users", [day])
"""
        tables = {
            "raw.db_posts": table(),
            "clean.posts": table(job="other"),
            "clean.users": table(job="other"),
        }
        errors = v.check_code(tables, {"a": code})
        self.assertEqual(len(errors), 2, errors)
        self.assert_error(errors, "mart.new_daily: a.py에 있지만")
        self.assert_error(errors, "clean.posts: 만드는 작업은 other")

    def test_planned_changes_to_built_with_the_code(self):
        tables = {"mart.x_daily": table(status="planned")}
        errors = v.check_code(tables, {"a": 'lake.write(frame, "mart/x_daily", day)'})
        self.assert_error(errors, "built로")

    def test_dictionary_and_list_name_the_same_tables(self):
        errors = v.check_dictionary({"mart.a": table()}, "| `mart.b` |")
        self.assert_error(errors, "mart.a: 데이터 사전")
        self.assert_error(errors, "mart.b: 데이터 사전에만")

    def test_a_column_keeps_one_type(self):
        text = """
### `mart.a`
| `post_id`, `rank` | BIGINT, INT | 글, 순위 |
### `mart.b`
| `rate`, `share` | DECIMAL(5,4) | 비율 |
| `post_id` | STRING | 글 |
"""
        self.assertEqual(len(v.columns(text)), 5)
        self.assertEqual(len(v.check_columns(text)), 1)
        self.assert_error(v.check_columns(text), "mart.b.post_id: 타입이 STRING")

    def test_find_reads_dictionary_columns(self):
        found = v.find("received_like_count")
        self.assertTrue(any("mart.fact_member_day.received" in line for line in found), found)

    def test_find_shows_existing_tables_first(self):
        found = "\n".join(v.find("posts"))
        self.assertIn("clean.posts", found)
        self.assertIn("tmi.posts  [MariaDB]", found)


if __name__ == "__main__":
    unittest.main()
