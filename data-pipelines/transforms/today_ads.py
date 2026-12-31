"""오늘 지금까지의 광고 성과를 광고주와 관리자 화면에 잠정값으로 넣는다(요청서 4).

- today_search가 3시간마다 정리한 오늘 이벤트를 그대로 읽는다. Kafka를 따로 읽지 않는다.
- 세는 기준과 저장하는 모양은 ad_mart와 같다. 오늘 행은 모두 is_provisional=1이다.
- 다음 날 06:00에 ad_mart가 같은 자리를 확정한 값으로 바꾼다. 지난날의 전환도 그때 고친다.
- 오늘 폴더에만 쓰고, 확정 폴더와 품질 검사 결과는 바꾸지 않는다.
"""

from datetime import date, timedelta

import ad_mart as mart
from lake import RAW_ROOT
from sqlalchemy.engine import Engine

JOB = "today_ads"


def copy(lake, engine: Engine, day: date) -> None:
    """오늘의 거래와 지금의 소재 정보. 사진 위치는 가장 새 첨부 사본에서 찾는다."""
    spark = lake.spark
    for name, (schema, _) in mart.COPIES.items():
        frame = spark.createDataFrame(mart.fetch(engine, name, day), schema)
        lake.write(frame, f"{RAW_ROOT}/{name}", day)
        lake.read(f"{RAW_ROOT}/{name}", [day]).createOrReplaceTempView(name)
    past = (day - timedelta(days=back) for back in range(1, 8))
    media = next((day for day in past if lake.has(mart.MEDIA, day)), None)
    if media is None:
        raise SystemExit("최근 7일의 첨부 사본이 없습니다. db_daily를 먼저 확인하세요.")
    lake.read(mart.MEDIA, [media]).createOrReplaceTempView("db_media_assets")
    lake.write(spark.sql(mart.LEDGER_SQL), mart.LEDGER, day)
    lake.write(spark.sql(mart.CATALOG_SQL), mart.CATALOG, day)


def measure(lake, engine: Engine, day: date) -> list[dict]:
    """화면에 넣을 오늘의 숫자. 아직 하루가 끝나지 않아 모두 잠정이다."""
    if wrong := [name for name, gap in mart.ledger_checks(engine, day).items() if gap]:
        raise SystemExit(f"거래 기록이 맞지 않아 오늘의 광고 성과를 바꾸지 않았습니다: {wrong}")
    copy(lake, engine, day)
    frame, ads = mart.impressions(lake.spark, lake, day, day, day, {day})
    frame = frame.where(frame.dt == day).drop("dt").cache()
    frame.createOrReplaceTempView("fact")
    tables = [lake.spark.sql(query).collect() for query in mart.TABLES.values()]
    saved = [[row.asDict() for row in rows] for rows in tables]
    frame.unpersist()
    ads.unpersist()
    return [row | {"is_provisional": True} for row in mart.shown_rows(day, *saved)]
