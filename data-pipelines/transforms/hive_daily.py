"""매일 배치가 끝난 뒤 레이크 표의 날짜 폴더를 Hive Metastore에 등록하는 Spark 작업이다.

- 등록 한 건은 hive_catalog.register_day와 같다. 표마다 따로 하고,
  한 표가 실패해도 나머지는 계속한 뒤 실패로 끝난다.
- 어제와 그제를 본다. lake_daily가 다시 만드는 날과 같다. 이미 등록된 날은 바꿀 것이 없다.
- 등록할 표(HIVE_TABLES)를 정해야 돈다. HIVE_APPLY=1이 아니면 문장만 출력한다.
- 실행 방법과 켜는 순서는 HIVE_CATALOG.md의 '매일 자동 등록'에 있다.
"""

import os
import sys
from argparse import ArgumentParser
from collections.abc import Callable, Iterable
from datetime import date, timedelta
from itertools import pairwise
from typing import NamedTuple

from hive_catalog import TWO_LEVEL, CatalogError, registry, registry_path

JOB = "hive_daily"
TABLES_ENV, BASE_ENV, APPLY_ENV = "HIVE_TABLES", "HIVE_LAKE_BASE", "HIVE_APPLY"


class Outcome(NamedTuple):
    table: str
    day: date
    status: str  # registered | unchanged | planned | not_ready | failed
    detail: str = ""


def days_for(day: date) -> list[date]:
    """lake_daily가 매일 다시 만드는 어제와 그제. 오래된 날부터."""
    return [day - timedelta(days=1), day]


def chosen(tables: dict[str, dict], wanted: str | None) -> list[str]:
    """등록할 표. 'all'은 만든 표 전부(두 단계 표 제외), 아니면 쉼표로 적은 표만.

    정하지 않았거나, 목록에 없거나(오타), 만들지 않았거나, 아직 등록하지 못하는 표가 있으면
    Spark를 켜기 전에 멈춘다. 잘못 적은 표가 not_ready로 조용히 넘어가지 않게 한다.
    """
    wanted = (wanted or "").strip()
    if wanted == "all":
        return sorted(
            t for t, e in tables.items() if e.get("status") == "built" and t not in TWO_LEVEL
        )
    names = [n.strip() for n in wanted.split(",") if n.strip()]
    if not names:
        raise CatalogError(f"{TABLES_ENV}가 없어 등록할 표를 모릅니다(all 또는 쉼표 목록)")
    if len(set(names)) != len(names):
        raise CatalogError(f"{TABLES_ENV}에 같은 표가 두 번 있습니다: {names}")
    wrong = [n for n in names if n in TWO_LEVEL or tables.get(n, {}).get("status") != "built"]
    if wrong:
        raise CatalogError(
            f"{TABLES_ENV}에 등록할 수 없는 표가 있습니다(목록에 없음·미완성·두 단계): {wrong}"
        )
    return names


def register_all(
    names: Iterable[str],
    days: Iterable[date],
    is_ready: Callable[[str, date], bool],
    register: Callable[[str, date], list[str]],
    apply: bool,
    schema: Callable[[str, date], object] | None = None,
    compare: Callable[[object, object], object] | None = None,
) -> list[Outcome]:
    """표마다 날짜 순으로 등록한다. 표 안에서 실패하면 그 표의 남은 날은 건너뛴다.

    schema·compare가 있으면 먼저 준비된 날끼리 폴더 스키마를 견준다. 처음 등록할 때는
    앞날을 아직 등록하지 않아 뒷날과 비교되지 않으므로(열 이름이 바뀐 #518 같은 경우),
    하나라도 맞지 않으면 그 표는 아무 날도 등록하지 않는다.
    """
    days = sorted(days)
    out: list[Outcome] = []
    for name in names:
        try:
            ready = [day for day in days if is_ready(name, day)]
            if schema and compare and len(ready) > 1:
                found = [schema(name, day) for day in ready]
                for before, after in pairwise(found):
                    compare(before, after)
        except Exception as error:  # Spark·Metastore 오류도 이 표만 멈춘다
            out.append(Outcome(name, days[0], "failed", f"{type(error).__name__}: {error}"))
            continue
        for day in days:
            if day not in ready:
                out.append(Outcome(name, day, "not_ready"))
                continue
            try:
                steps = register(name, day)
            except Exception as error:
                out.append(Outcome(name, day, "failed", f"{type(error).__name__}: {error}"))
                break
            status = "unchanged" if not steps else "registered" if apply else "planned"
            out.append(Outcome(name, day, status, ";\n".join(steps)))
    return out


def summary(outcomes: list[Outcome]) -> tuple[dict[str, int], list[Outcome]]:
    counts: dict[str, int] = {}
    for o in outcomes:
        counts[o.status] = counts.get(o.status, 0) + 1
    return counts, [o for o in outcomes if o.status == "failed"]


def report(outcomes: list[Outcome]) -> int:
    """결과를 출력하고 종료 코드를 돌려준다. 실패가 하나라도 있으면 1."""
    for o in outcomes:
        print(f"{o.table} dt={o.day}: {o.status}" + (f"\n{o.detail}" if o.detail else ""))
    counts, failed = summary(outcomes)
    print(f"{JOB}: {counts}")
    return 1 if failed else 0


def main(argv: list[str] | None = None) -> int:
    from daily import yesterday

    parser = ArgumentParser(description=__doc__.splitlines()[0])
    last = yesterday()
    parser.add_argument("--date", type=date.fromisoformat, default=last, help="없으면 어제")
    day = parser.parse_args(argv).date
    if day > last:
        raise SystemExit("아직 끝나지 않은 날은 등록하지 않습니다.")
    tables = registry(registry_path())
    names = chosen(tables, os.environ.get(TABLES_ENV))
    base = os.environ.get(BASE_ENV, "")
    apply = os.environ.get(APPLY_ENV) == "1"

    import hive_catalog as hive
    from pyspark.sql import SparkSession  # 운영 gateway에서만 있음

    spark = SparkSession.builder.appName(f"tmi-hive-daily {day}").enableHiveSupport().getOrCreate()
    spark.conf.set("spark.sql.session.timeZone", "UTC")
    spark.sparkContext.setLogLevel("WARN")
    try:
        outcomes = register_all(
            names,
            days_for(day),
            lambda name, d: hive.ready(spark, hive.day_folder(base, name, d)),
            lambda name, d: hive.register_day(spark, name, d, base, tables, apply=apply),
            apply,
            lambda name, d: hive._found(
                spark, name, hive.day_folder(base, name, d), ["dt"], tables
            ),
            hive.drift,
        )
    finally:
        spark.stop()
    code = report(outcomes)
    url = os.environ.get("ANALYTICS_DATABASE_URL")
    if url:
        from daily import recorded
        from sqlalchemy import create_engine

        with recorded(create_engine(url), JOB, day) as run:
            run["rows"] = sum(o.status == "registered" for o in outcomes)
            if code:
                raise SystemExit("등록하지 못한 표가 있습니다.")
    return code


if __name__ == "__main__":
    sys.exit(main())
