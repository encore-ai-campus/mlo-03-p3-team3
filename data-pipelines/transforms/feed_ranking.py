"""추천 피드에서 관심을 보일지 예측할 때 쓸 자료를 만든다(요청서 1, AI-ready). 학습은 하지 않는다.

  bash run_batch.sh feed_ranking --date 2027-01-04 --days 28

- 추천 피드의 노출 한 번이 한 행이고, 관심을 보였으면 정답이 1이다.
- 특징은 글이 보이기 시작한 시각(as_of_at)까지 알던 값만 쓴다.
- 폴더는 /ai/feed_ranking/v=<만든 날짜>다. 다 만든 버전은 고치지 않는다.
"""

import json
import os
from argparse import ArgumentParser
from datetime import date, timedelta

from ad_mart import session
from ad_training import split_days
from daily import KST, recorded, show, utcnow, yesterday
from db_daily import HASHTAGS, MEDIA, POSTS
from feed_daily import CONTENT_SQL, FACT, INTEREST, REACT_MINUTES, settled
from lake import AI, Lake
from lake_daily import days_between, save_checks
from sqlalchemy import create_engine
from sqlalchemy.engine import Engine

JOB = "feed_ranking"
NAME = "feed_ranking"
DAYS = 28
MIN_DAYS = 3  # 학습, 검증, 시험에 하루씩은 있어야 한다.
COPY_DAYS = 7  # 사본이 이보다 오래 끊겼으면 옛 값을 쓰지 않는다.
TEST_TAG = "eaos테스트"  # 시험으로 올린 글의 태그

ROWS_SQL = f"""
WITH shown AS (
  SELECT *,
         -- 이 날의 관심까지 안다. 자정 직후에는 전날의 반응을 {REACT_MINUTES}분 동안 기다린다.
         date_sub(date(exposed_at + INTERVAL 9 HOURS - INTERVAL {REACT_MINUTES} MINUTES), 1)
           AS interest_dt
  FROM fact WHERE dt IN ({{days}})
), copies AS (
  SELECT dt AS copy_dt, max(captured_at) AS captured_at FROM posts GROUP BY dt
), dated AS (
  -- 보이기 전에 뜬 가장 새 사본
  SELECT s.impression_id, max_by(struct(c.copy_dt, c.captured_at), c.captured_at) AS c
  FROM shown s JOIN copies c ON c.captured_at <= s.exposed_at
   AND c.captured_at > s.exposed_at - INTERVAL {COPY_DAYS} DAYS
  GROUP BY s.impression_id
), tagged AS (
  SELECT DISTINCT dt, post_id, hashtag_id, tag_name FROM tags
), by_tag AS (
  SELECT s.impression_id, count_if(i.interested_count > 0) AS matched,
         sum(i.impression_count) AS seen, sum(i.interested_count) AS liked
  FROM shown s JOIN dated d ON d.impression_id = s.impression_id
  JOIN tagged t ON t.dt = d.c.copy_dt AND t.post_id = s.post_id
  JOIN interest i ON i.dt = s.interest_dt AND i.user_id = s.user_id
   AND i.interest_type = 'tag' AND i.interest_id = t.hashtag_id
  GROUP BY s.impression_id
), tests AS (
  SELECT DISTINCT post_id FROM tagged WHERE tag_name = '{TEST_TAG}'
), kinds AS (
  SELECT dt, post_id, kind FROM media_kinds
)
SELECT s.impression_id AS sample_id, s.exposed_at AS as_of_at,
       CASE WHEN s.is_not_interested THEN 0
            WHEN s.is_liked OR s.is_bookmarked OR s.is_commented OR s.is_author_followed
              OR s.is_interested THEN 1 ELSE 0 END AS label,
       int(coalesce(g.matched, 0)) AS f_matched_tag_count,
       coalesce(g.seen, 0) AS f_tag_impression_count,
       coalesce(g.liked, 0) AS f_tag_interested_count,
       coalesce(a.impression_count, 0) AS f_author_impression_count,
       coalesce(a.interested_count, 0) AS f_author_interested_count,
       (unix_millis(s.exposed_at) - unix_millis(p.post_created_at)) / 3600000D AS f_post_age_hours,
       p.like_count AS f_like_count, p.comment_count AS f_comment_count,
       p.title_length AS f_title_length, p.content_length AS f_content_length,
       coalesce(k.kind, 'text') AS f_content_type,
       s.candidate_source AS f_candidate_source, s.feed_position AS f_feed_position,
       CASE {{splits}} END AS split, s.is_virtual, s.user_id, s.post_id, s.dt,
       d.c.captured_at AS captured_at,
       -- 왜 빠졌는지 한 가지만 센다. 비어 있으면 자료에 넣는다.
       CASE WHEN s.surface <> 'home_recommended' THEN 'other_surface'
            WHEN s.user_id IS NULL THEN 'guest'
            WHEN x.post_id IS NOT NULL THEN 'test_post'
            WHEN s.candidate_source IS NULL THEN 'unknown_source'
            WHEN p.post_id IS NULL THEN 'no_copy_before' END AS reason
FROM shown s
LEFT JOIN dated d ON d.impression_id = s.impression_id
LEFT JOIN posts p ON p.dt = d.c.copy_dt AND p.post_id = s.post_id
LEFT JOIN kinds k ON k.dt = d.c.copy_dt AND k.post_id = s.post_id
LEFT JOIN by_tag g ON g.impression_id = s.impression_id
LEFT JOIN interest a ON a.dt = s.interest_dt AND a.user_id = s.user_id
 AND a.interest_type = 'author' AND a.interest_id = s.author_id
LEFT JOIN tests x ON x.post_id = s.post_id
"""


def make(spark, lake: Lake, engine: Engine, days: list[date], version: date) -> dict:
    """자료를 저장하고 설명(_card.json)의 내용을 돌려준다."""
    folder = f"{lake.root}/{AI}/{NAME}/v={version}"
    path = lake.hadoop.Path(f"{folder}/_card.json")
    if lake.fs.exists(path):
        raise SystemExit(f"v={version}은 이미 만들었습니다. 만든 버전은 고치지 않습니다.")
    chosen = [day for day in days if settled(lake, day)]
    if chosen:  # 추천된 이유를 남기기 전의 날은 쓸 행이 없어 나누기에서도 뺀다.
        with_source = lake.read(FACT, chosen).where(
            "surface = 'home_recommended' AND candidate_source IS NOT NULL AND user_id IS NOT NULL"
        )
        chosen = sorted(row.dt for row in with_source.select("dt").distinct().collect())
    if len(chosen) < MIN_DAYS:
        raise SystemExit(
            f"추천된 이유가 있는 확정된 날이 {len(chosen)}일입니다. {MIN_DAYS}일부터 만듭니다."
        )
    first, last = chosen[0], chosen[-1]
    copied = days_between(first - timedelta(days=COPY_DAYS + 1), last)
    if not any(lake.has(POSTS, day) for day in copied):
        raise SystemExit("노출보다 먼저 뜬 글 사본이 없습니다. db_daily를 먼저 실행하세요.")
    known = days_between(first - timedelta(days=2), last)
    lake.read(FACT, chosen).createOrReplaceTempView("fact")
    lake.read(INTEREST, known).createOrReplaceTempView("interest")
    lake.read(POSTS, copied).createOrReplaceTempView("posts")
    lake.read(HASHTAGS, copied).createOrReplaceTempView("tags")
    lake.read(MEDIA, copied).createOrReplaceTempView("media")
    kinds = CONTENT_SQL.format(media="media")
    kinds = kinds.replace("SELECT post_id", "SELECT dt, post_id").replace(
        "GROUP BY post_id", "GROUP BY dt, post_id"
    )
    spark.sql(kinds).createOrReplaceTempView("media_kinds")

    splits = split_days(chosen)
    rows = spark.sql(
        ROWS_SQL.format(
            days=", ".join(f"DATE'{day}'" for day in chosen),
            splits=" ".join(f"WHEN s.dt = DATE'{day}' THEN '{to}'" for day, to in splits.items()),
        )
    ).cache()
    good = rows.where("reason IS NULL")
    if save_checks(engine, last, {"DQ-T06": good.where("captured_at > as_of_at").count()}):
        raise SystemExit("보이기 시작한 뒤에 뜬 값이 섞여 자료를 만들지 않았습니다.")
    good.drop("reason", "captured_at").coalesce(1).write.mode("overwrite").parquet(folder)

    saved = spark.read.parquet(folder)
    total = saved.selectExpr(
        "count(*) AS n", "count(DISTINCT sample_id) AS keys", "coalesce(sum(label), 0) AS ones"
    ).first()
    if total.n != total["keys"]:
        raise SystemExit("같은 노출이 두 번 들어가 설명을 쓰지 않았습니다. 이 버전은 쓰지 마세요.")
    counts = ("count(*) AS n", "sum(label) AS ones", "count(DISTINCT user_id) AS members")

    def by(column: str) -> dict:
        from pyspark.sql import functions as F

        grouped = saved.groupBy(column).agg(*(F.expr(count) for count in counts)).collect()
        return {
            row[column]: {
                "rows": row.n,
                "positives": row.ones,
                "positive_rate": round(row.ones / row.n, 6),
                "members": row.members,
            }
            for row in grouped
        }

    parts, who = by("split"), by("is_virtual")
    dropped = rows.where("reason IS NOT NULL").groupBy("reason").count().collect()
    card = {
        "name": NAME,
        "version": str(version),
        "made_at": utcnow().isoformat(timespec="seconds") + "Z",
        # install_spark.sh가 코드를 푼 폴더. 이름에 커밋이 들어 있다.
        "code": os.path.basename(os.path.realpath(f"{os.path.dirname(__file__)}/../..")),
        "from": str(first),
        "to": str(last),
        "missing_days": [str(day) for day in days if day not in chosen],
        "missing_interest_days": [str(day) for day in known if not lake.has(INTEREST, day)],
        "rows": total.n,
        "positives": total.ones,
        "positive_rate": round(total.ones / total.n, 6) if total.n else None,
        "splits": {
            name: part | {"days": [str(day) for day, to in splits.items() if to == name]}
            for name, part in parts.items()
        },
        "members": {"virtual" if made else "real": part for made, part in who.items()},
        "excluded": {row.reason: row["count"] for row in dropped},
        "label": "관심 없음을 누르지 않았고, 반응했거나 5초 이상 봤으면 1",
        "features": [name for name in saved.columns if name.startswith("f_")],
        "sources": [FACT, INTEREST, POSTS, HASHTAGS, MEDIA],
    }
    rows.unpersist()
    # 설명이 있어야 다 만든 버전이다. 도중에 멈추면 같은 날 다시 만들 수 있다.
    out = lake.fs.create(path, True)
    out.write(bytearray(json.dumps(card, ensure_ascii=False, indent=2), "utf-8"))
    out.close()
    return card


def main() -> None:
    parser = ArgumentParser(description=__doc__.splitlines()[0])
    last = yesterday() - timedelta(days=1)
    parser.add_argument(
        "--date", type=date.fromisoformat, default=last, help="마지막 날. 없으면 그제"
    )
    parser.add_argument("--days", type=int, default=DAYS, help=f"며칠 치. 없으면 {DAYS}")
    args = parser.parse_args()
    if args.date > last or args.days < 1:
        raise SystemExit("다음 날의 정리까지 끝난 날만 쓸 수 있습니다.")
    engine = create_engine(os.environ["ANALYTICS_DATABASE_URL"])
    with recorded(engine, JOB, args.date) as run:
        spark = session(f"tmi-feed-ranking {args.date}")
        days = days_between(args.date - timedelta(days=args.days - 1), args.date)
        version = (utcnow() + KST).date()
        card = make(spark, Lake(spark, os.environ["LAKE_DIR"]), engine, days, version)
        run["rows"] = card["rows"]
        show(args.date, {"행": card["rows"], "관심": card["positives"]})
        spark.stop()


if __name__ == "__main__":
    main()
