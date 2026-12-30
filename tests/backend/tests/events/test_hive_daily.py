"""매일 자동 등록 (transforms/hive_daily.py). Spark 없이 표·날짜 고르기와 실패 처리만 본다."""

import sys
from datetime import date, timedelta
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "data-pipelines/transforms"))
import hive_catalog as hive  # noqa: E402
import hive_daily as daily_reg  # noqa: E402

D = date(2026, 12, 29)


def test_days_for_is_yesterday_and_day_before():
    assert daily_reg.days_for(D) == [date(2026, 12, 28), D]


def test_chosen_needs_explicit_tables():
    tables = {
        "clean.a": {"status": "built"},
        "raw.events": {"status": "built"},
        "clean.p": {"status": "planned"},
    }
    with pytest.raises(hive.CatalogError, match="HIVE_TABLES"):
        daily_reg.chosen(tables, None)
    with pytest.raises(hive.CatalogError, match="HIVE_TABLES"):
        daily_reg.chosen(tables, "  ")
    assert daily_reg.chosen(tables, "all") == ["clean.a"]
    assert daily_reg.chosen(tables, " clean.a , mart.b ") == ["clean.a", "mart.b"]
    with pytest.raises(hive.CatalogError, match="두 번"):
        daily_reg.chosen(tables, "clean.a,clean.a")


def test_register_all_keeps_going_after_one_table_fails():
    calls = []

    def ready(name, day):
        return not (name == "clean.dim" or (name == "clean.a" and day == D))

    def register(name, day):
        calls.append((name, day))
        if name == "clean.bad":
            raise hive.CatalogError("열 순서가 바뀜")
        return [] if name == "clean.same" else ["ALTER TABLE x"]

    out = daily_reg.register_all(
        ["clean.a", "clean.bad", "clean.dim", "clean.same"],
        [D, D - timedelta(days=1)],
        ready,
        register,
        True,
    )
    got = [(o.table, o.day.day, o.status) for o in out]
    assert got == [
        ("clean.a", 28, "registered"),
        ("clean.a", 29, "not_ready"),
        ("clean.bad", 28, "failed"),  # 실패하면 그 표의 남은 날은 건너뜀
        ("clean.dim", 28, "not_ready"),
        ("clean.dim", 29, "not_ready"),
        ("clean.same", 28, "unchanged"),
        ("clean.same", 29, "unchanged"),
    ]
    assert ("clean.bad", D) not in calls
    assert "열 순서" in out[2].detail
    assert daily_reg.report(out) == 1


def test_register_all_without_apply_only_plans():
    out = daily_reg.register_all(
        ["clean.a"], [D], lambda n, d: True, lambda n, d: ["CREATE"], False
    )
    assert [o.status for o in out] == ["planned"]
    assert daily_reg.report(out) == 0


def test_ready_errors_count_as_failure():
    def ready(name, day):
        raise RuntimeError("namenode 응답 없음")

    out = daily_reg.register_all(["clean.a"], [D], ready, lambda n, d: [], True)
    assert out[0].status == "failed" and "namenode" in out[0].detail
