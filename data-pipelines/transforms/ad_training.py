"""광고 반응을 예측하는 모델이 배울 자료를 만든다(요청서 4, AI-ready). 학습은 하지 않는다.

  bash run_batch.sh ad_training --date 2026-12-27 --days 28

- 화면에 나온 광고 한 번이 한 행이고, 정답은 네 가지다(LABELS). 무효 클릭은 0으로 두지 않고 뺀다.
- 유효 노출이 아니면 label_viewable만 있고 나머지는 NULL이다. 안 본 것은 싫어한 것이 아니다.
- 특징은 광고를 내보낸 시각(as_of_at)까지 알던 값만 쓴다.
- 폴더는 /ai/ad_click_training/v=<만든 날짜>다. 다 만든 버전은 고치지 않는다.
"""

import json
import os
from argparse import ArgumentParser
from datetime import date, timedelta

from ad_mart import CATALOG, EVENTS, FACT, REACTED, widened
from daily import KST, batch, show, utcnow, yesterday
from lake import AI, Lake
from lake_daily import days_between

JOB = "ad_training"
NAME = "ad_click_training"
DAYS = 28
BEFORE_DAYS = 28  # 소재의 지난 클릭률을 세는 기간
# 맞춤형 광고를 끈 회원, 비회원, 켰는지 모르는 노출에는 지면과 시간만 쓴다.
PLAIN = ("f_placement", "f_slot_index", "f_feed_position", "f_hour", "f_weekday")
PERSONAL = {
    "f_match_reason": "s.match_reason",
    "f_user_day_nth": "n.nth",
    "f_landing_type": "k.landing_type",
    "f_link_type": "k.link_type",
    "f_headline_length": "k.headline_length",
    "f_body_length": "k.body_length",
    "f_has_image": "k.image_key IS NOT NULL",
    "f_creative_prev_viewable": "coalesce(b.viewable, 0)",
    "f_creative_prev_ctr": "b.clicks / b.viewable",
}
KST_TIME = "s.served_at + INTERVAL 9 HOURS"
PERSONAL_SQL = ", ".join(
    f"CASE WHEN s.is_personalized THEN {rule} END AS {name}" for name, rule in PERSONAL.items()
)

# 정답. 좋은 반응은 유효 클릭, 좋아요, 저장, 댓글 가운데 하나라도 한 것이다.
LABELS = {
    "label": ("유효 클릭이면 1", "CASE WHEN s.is_viewable THEN int(s.is_valid_click) END"),
    "label_engaged": (
        "유효 클릭, 좋아요, 저장, 댓글 가운데 하나라도 하면 1",
        "CASE WHEN s.is_viewable AND s.is_liked IS NOT NULL THEN "
        "int(s.is_valid_click OR s.is_liked OR s.is_bookmarked OR s.is_commented) END",
    ),
    "label_hidden": ("숨겼으면 1", "CASE WHEN s.is_viewable THEN int(s.is_hidden) END"),
    "label_viewable": ("유효 노출이면 1", "int(s.is_viewable)"),
}
LABELS_SQL = ", ".join(f"{rule} AS {name}" for name, (_, rule) in LABELS.items())

# 왜 빠졌는지 한 가지만 센다. 비어 있으면 자료에 넣는다.
REASON = """CASE WHEN is_recovered THEN 'served_event_lost' WHEN NOT is_exposed THEN 'not_exposed'
 WHEN is_clicked AND NOT is_valid_click THEN 'invalid_click' END"""
SAMPLES_SQL = f"""
WITH rows AS (
  SELECT * FROM fact WHERE dt IN ({{days}}) AND {REASON} IS NULL
), seen AS (
  -- 내보낼 때까지 그날 같은 소재를 본 횟수에 이번을 더한다.
  SELECT s.impression_id, count(p.impression_id) + 1 AS nth
  FROM rows s LEFT JOIN fact p ON p.user_id = s.user_id AND p.creative_id = s.creative_id
   AND p.exposed_at < s.served_at AND to_date(p.exposed_at + INTERVAL 9 HOURS) = s.dt
  GROUP BY s.impression_id
), before AS (
  -- 전날까지 일어난 노출과 클릭만 센다. 나중에 취소한 클릭도 그때는 유효했다.
  SELECT d.creative_id, d.is_virtual, d.dt, count_if(f.is_viewable) AS viewable,
         count_if(f.clicked_at < d.start AND (f.is_valid_click OR f.invalid_reason = 'reversed'))
           AS clicks
  FROM (SELECT DISTINCT creative_id, is_virtual, dt,
               timestamp(dt) - INTERVAL 9 HOURS AS start FROM rows) d
  JOIN fact f ON f.creative_id = d.creative_id AND f.is_virtual <=> d.is_virtual
   AND f.dt < d.dt AND f.dt >= d.dt - INTERVAL {BEFORE_DAYS} DAYS AND f.exposed_at < d.start
  GROUP BY d.creative_id, d.is_virtual, d.dt HAVING count_if(f.is_viewable) > 0
), known AS (
  -- 내보내기 전에 저장한 소재 정보. 새 소재라 없으면 그 뒤의 첫 번째 것을 쓴다.
  SELECT * FROM (
    SELECT s.impression_id, c.landing_type, c.link_type, c.headline_length, c.body_length,
           c.image_key, c.snapshot_at > s.served_at AS is_later,
           row_number() OVER (PARTITION BY s.impression_id ORDER BY c.snapshot_at > s.served_at,
             abs(unix_timestamp(c.snapshot_at) - unix_timestamp(s.served_at))) AS turn
    FROM rows s JOIN catalogs c ON c.creative_id = s.creative_id) WHERE turn = 1
)
SELECT s.impression_id AS sample_id, s.served_at AS as_of_at, {LABELS_SQL},
       s.placement AS f_placement, s.slot_index AS f_slot_index,
       s.feed_position AS f_feed_position,
       hour({KST_TIME}) AS f_hour, weekday({KST_TIME}) AS f_weekday,
       {PERSONAL_SQL},
       CASE {{splits}} END AS split, s.is_virtual, s.creative_id, s.dt,
       s.is_personalized, coalesce(k.is_later, true) AS is_catalog_later
FROM rows s JOIN seen n ON n.impression_id = s.impression_id
LEFT JOIN known k ON k.impression_id = s.impression_id
LEFT JOIN before b ON b.creative_id = s.creative_id AND b.is_virtual <=> s.is_virtual
 AND b.dt = s.dt
"""


def split_days(days: list[date]) -> dict[date, str]:
    """앞의 날로 배우고 뒤의 날로 채점한다. 섞으면 미래를 보고 배운다. 사흘보다 적으면 못 나눈다."""
    if len(days) < 3:
        return dict.fromkeys(days, "train")
    part = max(1, round(len(days) * 0.15))
    ordered = sorted(days)
    return {
        day: "test" if n >= len(days) - part else "valid" if n >= len(days) - 2 * part else "train"
        for n, day in enumerate(ordered)
    }


def usable(lake: Lake, days: list[date]) -> list[date]:
    """다음 날까지 정리가 끝난 날만 쓴다. 자정을 넘긴 클릭을 아직 모르면 정답이 틀린다."""
    return [
        day for day in days if lake.has(FACT, day) and lake.has(EVENTS, day + timedelta(days=1))
    ]


def make(spark, lake: Lake, days: list[date], version: date) -> dict:
    """자료를 저장하고 설명(_card.json)의 내용을 돌려준다."""
    from pyspark.sql.functions import expr

    folder = f"{lake.root}/{AI}/{NAME}/v={version}"
    path = lake.hadoop.Path(f"{folder}/_card.json")
    if lake.fs.exists(path):
        raise SystemExit(f"v={version}은 이미 만들었습니다. 만든 버전은 고치지 않습니다.")
    chosen = usable(lake, days)
    if not chosen:
        raise SystemExit("쓸 수 있는 날이 없습니다. ad_mart를 먼저 실행하세요.")
    first, last = chosen[0], chosen[-1]
    around = days_between(first - timedelta(days=BEFORE_DAYS), last)
    # 반응을 붙이기 전에 만든 날은 클릭만 알므로 label_engaged를 통째로 비운다.
    widened(lake, FACT, around, REACTED).cache().createOrReplaceTempView("fact")
    lake.read(
        CATALOG, days_between(first - timedelta(days=BEFORE_DAYS), yesterday())
    ).cache().createOrReplaceTempView("catalogs")
    listed = ", ".join(f"DATE'{day}'" for day in chosen)
    splits = split_days(chosen)
    cases = " ".join(f"WHEN s.dt = DATE'{day}' THEN '{name}'" for day, name in splits.items())
    made = spark.sql(SAMPLES_SQL.format(days=listed, splits=cases)).cache()
    helper = ("is_personalized", "is_catalog_later")
    made.drop(*helper).coalesce(1).write.mode("overwrite").parquet(folder)

    saved = spark.read.parquet(folder)
    counts = [f"count({name}) AS n_{name}" for name in LABELS]
    counts += [f"coalesce(sum({name}), 0) AS ones_{name}" for name in LABELS]
    total = saved.selectExpr("count(*) AS n", "count(DISTINCT sample_id) AS keys", *counts).first()
    if total.n != total["keys"]:
        raise SystemExit("같은 노출이 두 번 들어가 설명을 쓰지 않았습니다. 이 버전은 쓰지 마세요.")
    dropped = spark.sql(
        f"SELECT {REASON} AS reason, count(*) AS n FROM fact WHERE dt IN ({listed}) GROUP BY 1"
    ).collect()
    parts = saved.groupBy("split").agg(*map(expr, ["count(*) AS n", *counts])).collect()
    who = saved.groupBy("is_virtual").count().collect()
    names = {True: "virtual", False: "real", None: "unknown"}
    card = {
        "name": NAME,
        "version": str(version),
        "made_at": utcnow().isoformat(timespec="seconds") + "Z",
        "from": str(first),
        "to": str(last),
        "missing_days": [str(day) for day in days if day not in chosen],
        "rows": total.n,
        "labels": {
            name: {
                "meaning": meaning,
                "rows": total[f"n_{name}"],
                "positives": total[f"ones_{name}"],
                "positive_rate": round(total[f"ones_{name}"] / max(1, total[f"n_{name}"]), 6),
            }
            for name, (meaning, _) in LABELS.items()
        },
        "splits": {
            row.split: {
                "days": [str(day) for day, name in splits.items() if name == row.split],
                "rows": row.n,
                "positives": {name: row[f"ones_{name}"] for name in LABELS},
            }
            for row in parts
        },
        "members": {names[row.is_virtual]: row["count"] for row in who},
        "excluded": {row.reason: row.n for row in dropped if row.reason},
        "place_and_time_only": made.where("NOT coalesce(is_personalized, false)").count(),
        "catalog_saved_later": made.where("is_catalog_later").count(),
        "features": [name for name in saved.columns if name.startswith("f_")],
        "sources": [FACT, CATALOG],
    }
    return save_card(lake, path, card)


def save_card(lake: Lake, path, card: dict) -> dict:
    """설명이 있어야 다 만든 버전이다. 도중에 멈추면 같은 날 다시 만들 수 있다."""
    out = lake.fs.create(path, True)
    out.write(bytearray(json.dumps(card, ensure_ascii=False, indent=2), "utf-8"))
    out.close()
    return card


def asked_days(doc: str, days: int) -> list[date]:
    """--date로 끝나는 --days일. 다음 날의 정리까지 끝난 날만 쓴다."""
    parser = ArgumentParser(description=doc.splitlines()[0])
    last = yesterday() - timedelta(days=1)
    parser.add_argument(
        "--date", type=date.fromisoformat, default=last, help="마지막 날. 없으면 그제"
    )
    parser.add_argument("--days", type=int, default=days, help=f"며칠 치. 없으면 {days}")
    args = parser.parse_args()
    if args.date > last or args.days < 1:
        raise SystemExit("다음 날의 정리까지 끝난 날만 쓸 수 있습니다.")
    return days_between(args.date - timedelta(days=args.days - 1), args.date)


def main() -> None:
    days = asked_days(__doc__, DAYS)
    with batch(JOB, days[-1], f"tmi-ad-training {days[-1]}") as (run, spark, _):
        card = make(spark, Lake(spark, os.environ["LAKE_DIR"]), days, (utcnow() + KST).date())
        run["rows"] = card["rows"]
        ones = {name: found["positives"] for name, found in card["labels"].items()}
        show(days[-1], {"행": card["rows"]} | ones)


if __name__ == "__main__":
    main()
