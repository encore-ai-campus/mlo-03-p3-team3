"""#468 검색 단계와 지연 구간을 합산한다. 식별자는 Spark 바깥으로 내보내지 않는다."""

from datetime import date, datetime, timedelta

from daily import bounds, insert, recorded, utcnow, yesterday
from lake import CLEAN
from sqlalchemy import bindparam, text

JOB = "search_conversion_hourly"
SCOPES = ("all", "posts", "users", "tags")
COUNTS = (
    "searches",
    "results",
    "clicked",
    "posts",
    "views",
    "reactions",
    "members",
    "ms_under_100",
    "ms_100_299",
    "ms_300_499",
    "ms_500_plus",
    "ms_unknown",
)
COLUMNS = (
    "bucket_start",
    "metric",
    "dimension",
    "value",
    "is_provisional",
    "computed_at",
)
OWN_KEYS = (
    "bucket_start>=:start AND bucket_start<:end "
    "AND dimension IN :scopes AND metric IN :metrics"
)


def own_rows(statement):
    return text(statement).bindparams(
        bindparam("scopes", expanding=True), bindparam("metrics", expanding=True)
    )


# clicks는 #449에서 10분·동일 회원 검사를 거친다. 행동은 직전 클릭 한 건에 귀속한다.
# 같은 검색에서 글을 여러 개 눌렀어도 열람과 반응은 같은 클릭에 연결돼야 한다.
STAGES = """
WITH actions AS (
    SELECT event_id, post_id, occurred_at, user_id, session_id, true AS viewed
    FROM conversion_views WHERE session_id IS NOT NULL
    UNION ALL
    SELECT event_id, post_id, occurred_at, user_id, NULL, false
    FROM reactions WHERE is_added AND reaction_type = 'like' AND user_id IS NOT NULL
    UNION ALL
    SELECT event_id, post_id, occurred_at, author_id, NULL, false
    FROM comment_changes WHERE event_type = 'comment.created' AND author_id IS NOT NULL
), assigned AS (
    SELECT c.search_id, c.event_id AS click_id, a.occurred_at, a.viewed,
           row_number() OVER (
               PARTITION BY a.event_id ORDER BY c.occurred_at DESC, c.event_id
           ) AS nth
    FROM actions a JOIN clicks c ON c.object_type = 'post' AND c.object_id = a.post_id
      AND c.user_id <=> a.user_id AND (NOT a.viewed OR a.session_id = c.session_id)
      AND a.occurred_at >= c.occurred_at AND a.occurred_at < c.occurred_at + INTERVAL 30 MINUTES
), per_click AS (
    SELECT search_id, click_id, min(IF(viewed, occurred_at, NULL)) AS viewed_at,
           max(IF(NOT viewed, occurred_at, NULL)) AS reacted_at
    FROM assigned WHERE nth = 1 GROUP BY search_id, click_id
), per_search AS (
    SELECT c.search_id, bool_or(a.viewed_at IS NOT NULL) AS viewed,
           bool_or(a.reacted_at >= a.viewed_at) AS reacted
    FROM clicks c LEFT JOIN per_click a ON a.search_id = c.search_id AND a.click_id = c.event_id
    WHERE c.object_type = 'post' GROUP BY c.search_id
)
SELECT date_format(date_trunc('hour', f.searched_at), 'yyyy-MM-dd HH:mm:ss') AS bucket,
       f.search_scope AS scope, count(*) AS searches,
       count_if(NOT f.is_zero_result) AS results,
       count_if(NOT f.is_zero_result AND f.click_count > 0) AS clicked,
       count_if(NOT f.is_zero_result AND p.search_id IS NOT NULL) AS posts,
       count_if(NOT f.is_zero_result AND p.viewed) AS views,
       count_if(NOT f.is_zero_result AND p.reacted) AS reactions,
       count(DISTINCT f.user_id) AS members,
       count_if(f.latency_ms BETWEEN 0 AND 99) AS ms_under_100,
       count_if(f.latency_ms BETWEEN 100 AND 299) AS ms_100_299,
       count_if(f.latency_ms BETWEEN 300 AND 499) AS ms_300_499,
       count_if(f.latency_ms >= 500) AS ms_500_plus,
       count_if(f.latency_ms IS NULL OR f.latency_ms < 0) AS ms_unknown,
       bool_or(NOT f.is_final) AS pending
FROM conversion_facts f LEFT JOIN per_search p ON p.search_id = f.search_id
GROUP BY 1, 2
"""


def aggregate(lake, facts, days):
    """검색별 Gold와 같은 실행의 임시 뷰를 사용한다. 상세 열람은 post.viewed로만 잰다."""
    facts.createOrReplaceTempView("conversion_facts")
    source = f"{CLEAN}/post_views"
    if all(lake.has(source, day) for day in days):
        views = lake.read(source, days)
    else:
        # 예전 자료에 열람 표가 없으면 클릭 이후 단계는 미측정으로 둔다.
        views = lake.spark.createDataFrame(
            [],
            "event_id STRING, post_id BIGINT, occurred_at TIMESTAMP, user_id BIGINT, session_id STRING",
        )
    views.createOrReplaceTempView("conversion_views")
    return [row.asDict() for row in lake.spark.sql(STAGES).collect()]


def save(engine, day: date, groups: list[dict], expected: int) -> int:
    start, end = (at.replace(tzinfo=None) for at in bounds(day))
    indexed = {
        (datetime.fromisoformat(row["bucket"]), row["scope"]): row for row in groups
    }
    if (
        len(indexed) != len(groups)
        or sum(row["searches"] for row in groups) != expected
    ):
        raise ValueError("검색 단계 집계의 행 수가 Gold와 다릅니다.")
    rows = []
    now = utcnow()
    # 입력이 정상인 빈 시간도 명시적으로 저장해 미집계와 구분한다.
    for offset in range(24):
        at = start + timedelta(hours=offset)
        for scope in SCOPES:
            row = indexed.pop((at, scope), None)
            if row and not (
                row["searches"]
                >= row["results"]
                >= row["clicked"]
                >= row["posts"]
                >= row["views"]
                >= row["reactions"]
                >= 0
                and sum(row[k] for k in COUNTS if k.startswith("ms_"))
                == row["searches"]
            ):
                raise ValueError(
                    "검색 전환 단계 또는 지연 분포의 건수가 맞지 않습니다."
                )
            for key in COUNTS:
                rows.append(
                    {
                        "bucket_start": at,
                        "metric": f"search_flow_{key}",
                        "dimension": f"search_{scope}",
                        "value": row[key] if row else 0,
                        "is_provisional": row["pending"] if row else False,
                        "computed_at": now,
                    }
                )
    if indexed:
        raise ValueError("검색 일자나 범위를 확인하세요.")
    params = {
        "start": start,
        "end": end,
        "scopes": [f"search_{s}" for s in SCOPES],
        "metrics": [f"search_flow_{k}" for k in COUNTS],
    }
    with engine.begin() as db:
        existing = db.execute(
            own_rows(
                "SELECT bucket_start,dimension FROM tmi_admin.activity_hourly "
                f"WHERE {OWN_KEYS} AND metric='search_flow_searches' AND value>0 AND is_provisional=0"
            ),
            params,
        )
        final = {
            (str(row["bucket_start"]), row["dimension"])
            for row in rows
            if row["metric"] == "search_flow_searches"
            and not row["is_provisional"]
            and row["value"]
        }
        if any((str(at), scope) not in final for at, scope in existing):
            raise ValueError(
                "기존 확정 검색을 빈 구간이나 잠정값으로 덮을 수 없습니다."
            )
        db.execute(
            own_rows(f"DELETE FROM tmi_admin.activity_hourly WHERE {OWN_KEYS}"), params
        )
        insert(db, "activity_hourly", COLUMNS, rows)
    return len(rows)


def publish(lake, engine, facts, days, expected):
    """부가 통계의 실패로 이미 게시한 Gold나 #451의 집계를 중단하지 않는다."""
    day = days[0]
    try:
        with recorded(engine, JOB, day, backfill=day < yesterday()) as run:
            run["rows"] = save(engine, day, aggregate(lake, facts, days), expected)
    except Exception as exc:  # noqa: BLE001 - Spark와 DB 오류는 이 부가 집계에만 한정한다.
        print(
            f"{day} 검색 전환 집계 실패 ({type(exc).__name__}). 검색별 Gold는 유지합니다."
        )
