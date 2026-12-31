"""글의 태그와 검색어로 본 하루 트렌드. 하루에 한 번, 어제 것을 계산하는 Spark 배치다.

- trend_keywords_hourly: 그날 0시(한국 시간) 자리에 태그(content)와 검색어(search)의 하루 값을 쓴다.
- trend_cooccurrence_daily: 같은 글에 함께 달린 태그
- lake_daily가 정리한 clean을 읽는다. clean이 없거나 중요한 검사에 실패한 날은 계산하지 않는다.
- 작성자나 검색한 회원이 5명보다 적은 말과, 연락처로 보이는 말은 저장하지 않는다.
- 실행 방법과 기준은 TREND_DAILY.md에 있다.
"""

import os
import re
from argparse import ArgumentParser
from collections import Counter
from collections.abc import Iterable
from datetime import date, timedelta
from itertools import combinations
from math import log

from daily import KST, bounds, insert, no_events, recorded, show, yesterday
from lake import CLEAN, Lake
from late import redo
from search_rank_hourly import ranking_minutes
from silver import problem, rebuilt, require
from sqlalchemy import bindparam, create_engine, text
from sqlalchemy.engine import Engine

JOB = "trend_daily"
POSTS = "tmi.posts.changed.v1"  # hourly_tags.py가 읽는 토픽
BASELINE = 4  # 비교할 앞의 날 수. 바꾸면 점수가 달라져 지난 값과 견줄 수 없다.
MIN_PEOPLE = 5
MIN_BEFORE = 10  # 전날 이보다 적으면 증가율을 믿기 어려워 비워 둔다(기획서 §4.6).
MIN_PAIR = 3
# 전화번호, 주민등록번호, 계좌번호처럼 숫자가 이어지는 말, 이메일, 주소
PRIVATE = re.compile(r"(?:\d[ .\-_]?){7,}|@|https?:|www\.")

KEYWORDS = "trend_keywords_hourly"
PAIRS = "trend_cooccurrence_daily"
KEYWORD_COLUMNS = (
    "bucket_start",
    "source",
    "term",
    "doc_count",
    "unique_authors",
    "growth_rate",
    "tfidf_score",
    "is_provisional",
)
PAIR_COLUMNS = ("day", "term_a", "term_b", "co_docs", "pmi")
TERMS = text(
    "SELECT id, normalized FROM tmi.search_keywords "
    "WHERE id IN :ids AND review_status NOT IN ('rejected', 'excluded')"
).bindparams(bindparam("ids", expanding=True))

# 이 열은 café와 cafe, 서로 다른 이모지를 같은 말로 본다. 먼저 온(더 많이 나온) 말만 남긴다.
SAVE_KEYWORD = text(
    f"INSERT INTO tmi_admin.{KEYWORDS} ({', '.join(KEYWORD_COLUMNS)}) "
    f"SELECT {', '.join(':' + name for name in KEYWORD_COLUMNS)} WHERE NOT EXISTS "
    f"(SELECT 1 FROM tmi_admin.{KEYWORDS} "
    "WHERE bucket_start = :bucket_start AND source = :source AND term = :term)"
)

Count = tuple[int, int]  # 글이나 검색 수, 고유 회원 수


def allowed(term: str) -> bool:
    return not PRIVATE.search(term)


def growth_rate(docs: int, old: int | None, old_people: int | None) -> float | None:
    """오늘 건수와 증가율로 소수 회원의 전날 건수를 역산할 수 없게 한다."""
    if old is None or old < MIN_BEFORE or old_people is None or old_people < MIN_PEOPLE:
        return None
    return round((docs - old) / old, 10)


def scores(
    source: str, day: date, counts: dict[date, dict[str, Count]], past: list[date]
) -> list[dict]:
    """그날의 말마다 증가율과 점수. 늘 나오는 말일수록 점수가 낮다."""
    before = counts.get(day - timedelta(days=1), {}) if day - timedelta(days=1) in past else {}
    rows = []
    for term, (docs, people) in counts.get(day, {}).items():
        if people < MIN_PEOPLE or not allowed(term):
            continue
        old, old_people = before.get(term, (0, 0))
        seen = sum(term in counts.get(other, {}) for other in past)
        rows.append(
            {
                "bucket_start": bounds(day)[0].replace(tzinfo=None),
                "source": source,
                "term": term,
                "doc_count": docs,
                "unique_authors": people,
                "growth_rate": growth_rate(docs, old, old_people),
                "tfidf_score": round(docs * (log((1 + len(past)) / (1 + seen)) + 1), 10),
                "is_provisional": False,
            }
        )
    return rows


def pairs(day: date, tagged: Iterable[list[str]], shown: set[str]) -> list[dict]:
    """함께 달린 태그. 저장한 태그끼리만 본다. pmi가 0보다 크면 우연보다 자주 함께 나온다."""
    total, alone, together = 0, Counter(), Counter()
    for tags in tagged:
        total += 1
        kept = sorted(shown & set(tags))
        alone.update(kept)
        together.update(combinations(kept, 2))
    return [
        {
            "day": day,
            "term_a": a,
            "term_b": b,
            "co_docs": docs,
            "pmi": round(log(docs * total / (alone[a] * alone[b])), 10),
        }
        for (a, b), docs in together.items()
        if docs >= MIN_PAIR
    ]


def names(engine: Engine, ids: Iterable[int]) -> dict[int, str]:
    """검색어 번호의 정규화된 말. 운영자가 뺀 검색어는 주지 않는다."""
    ids, found = sorted(ids), {}
    with engine.connect() as db:
        for first in range(0, len(ids), 1000):
            found |= dict(db.execute(TERMS, {"ids": ids[first : first + 1000]}).all())
    return found


def save(engine: Engine, day: date, keywords: list[dict], together: list[dict]) -> int:
    """그날의 행을 모두 바꾼다."""
    with engine.begin() as db:
        db.execute(
            text(f"DELETE FROM tmi_admin.{KEYWORDS} WHERE bucket_start = :at"),
            {"at": bounds(day)[0].replace(tzinfo=None)},
        )
        db.execute(text(f"DELETE FROM tmi_admin.{PAIRS} WHERE day = :day"), {"day": day})
        if keywords:
            keywords = sorted(keywords, key=lambda row: (-row["doc_count"], row["term"]))
            db.execute(SAVE_KEYWORD, keywords)
        insert(db, PAIRS, PAIR_COLUMNS, together)
    return len(keywords) + len(together)


# ---- Spark ----


def local_day(at):
    from pyspark.sql import functions as F

    return F.to_date(at + F.expr(f"INTERVAL {KST.seconds // 3600} HOURS"))


def posts_of(lake: Lake, first: date, last: date):
    """지금 공개된 글. 글마다 가장 새 버전만 본다. 숨기거나 지운 글은 빠진다."""
    from pyspark.sql import functions as F

    # 끝은 자르지 않는다. 그 뒤에 숨기거나 지운 글도 알아야 뺄 수 있다.
    span = [first + timedelta(days=n) for n in range((max(last, yesterday()) - first).days + 1)]
    newest = F.max_by(
        F.struct("event_id", "author_id", "post_status", "post_created_at"), "content_version"
    ).alias("p")
    tags = lake.read(f"{CLEAN}/post_change_tags", span).groupBy("event_id")
    return (
        lake.read(f"{CLEAN}/post_changes", span)
        .groupBy("post_id")
        .agg(newest)
        .select("p.*")
        .where(F.col("post_status") == "active")
        .withColumn("day", local_day(F.col("post_created_at")))
        .where(F.col("day").between(F.lit(first), F.lit(last)))
        .join(tags.agg(F.collect_set("tag_name").alias("tags")), "event_id", "left")
        .select(
            "day", "author_id", F.coalesce("tags", F.array().cast("array<string>")).alias("tags")
        )
    )


def searches_of(lake: Lake, days: Iterable[date]):
    """검색 순위에 쓰는 검색. 같은 회원이 같은 말을 1분 안에 다시 찾으면 한 번이다."""
    from pyspark.sql import functions as F

    days = sorted(days)
    start, end = (at.replace(tzinfo=None) for at in (bounds(days[0])[0], bounds(days[-1])[1]))
    searches = lake.read(f"{CLEAN}/searches", days).withColumnRenamed("occurred_at", "searched_at")
    return ranking_minutes(searches, start, end).select(
        local_day(F.col("minute")).alias("day"),
        F.col("user_id").alias("who"),
        F.col("keyword_id").alias("term"),
    )


def per_day(rows) -> dict[date, dict]:
    """날짜별로 말마다 (건수, 고유 회원 수). rows에는 day, term, who가 있다."""
    from pyspark.sql import functions as F

    counted = rows.groupBy("day", "term").agg(
        F.count("*").alias("docs"), F.countDistinct("who").alias("people")
    )
    found: dict[date, dict] = {}
    for row in counted.collect():
        found.setdefault(row.day, {})[row.term] = (row.docs, row.people)
    return found


def work(lake: Lake, engine: Engine, day: date) -> int:
    from pyspark.sql import functions as F

    require(lake, engine, day)
    past = []
    for other in (day - timedelta(days=back) for back in range(1, BASELINE + 1)):
        if reason := problem(lake, engine, other):
            print(f"{other}과는 비교하지 않습니다: {reason}")
        else:
            past.append(other)
    posts = posts_of(lake, min([day, *past]), day).cache()
    tags = posts.select("day", F.col("author_id").alias("who"), F.explode("tags").alias("term"))
    content = per_day(tags)
    ids = per_day(searches_of(lake, [day, *past]))
    terms = names(engine, {number for found in ids.values() for number in found})
    search = {
        when: {terms[number]: value for number, value in found.items() if number in terms}
        for when, found in ids.items()
    }
    if not content.get(day) and not search.get(day):
        raise no_events(day)
    keywords = scores("content", day, content, past)
    shown = {row["term"] for row in keywords}
    tagged = [row.tags for row in posts.where(F.col("day") == F.lit(day)).select("tags").collect()]
    posts.unpersist()
    together = pairs(day, tagged, shown)
    keywords += scores("search", day, search, past)
    show(
        day,
        {
            "tags": len(shown),
            "searches": len(keywords) - len(shown),
            "pairs": len(together),
            "days compared": len(past),
        },
    )
    return save(engine, day, keywords, together)


def main() -> None:
    from pyspark.sql import SparkSession

    parser = ArgumentParser(description=__doc__.splitlines()[0])
    last = yesterday()
    parser.add_argument(
        "--date",
        type=date.fromisoformat,
        help="한국 시간 날짜. 없으면 어제와, lake_daily가 다시 만든 날",
    )
    asked = parser.parse_args().date
    day = asked or last
    if day > last:
        raise SystemExit("아직 끝나지 않은 날은 계산하지 않습니다.")
    engine = create_engine(os.environ["ANALYTICS_DATABASE_URL"])
    with recorded(engine, JOB, day) as run:
        spark = (
            SparkSession.builder.appName(f"tmi-trend-daily {day}")
            .config("spark.sql.session.timeZone", "UTC")
            .config("spark.sql.shuffle.partitions", "4")
            .getOrCreate()
        )
        spark.sparkContext.setLogLevel("WARN")
        lake = Lake(spark, os.environ["LAKE_DIR"])
        run["rows"] = work(lake, engine, day)
        if asked is None:
            redo(engine, JOB, rebuilt(engine, JOB, day), lambda past: work(lake, engine, past))
        spark.stop()


if __name__ == "__main__":
    main()
