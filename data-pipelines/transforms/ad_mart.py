"""광고 노출 한 번이 한 행인 표와 소재별 하루 성과를 만드는 Spark 배치다(요청서 4).

- raw/db_*: 광고 DB 표의 하루 사본. 연락처와 운영자 메모는 가져오지 않는다.
  사진 위치는 db_daily가 뜬 raw/db_media_assets에서 읽는다.
- clean/ad_ledger, clean/ad_catalog: 노출 번호로 이은 과금 기록과 그날의 소재 정보.
- mart/fact_ad_impression, ad_daily, ad_fatigue_daily: 분석 표.
- tmi_admin.activity_hourly: 광고주와 관리자 화면이 읽는 소재별 하루 숫자.
- tmi_admin.moderation_incidents: 광고를 지나치게 많이 누른 회원(N09). 판단은 운영자가 한다.
- 전환은 클릭 뒤 7일을 기다리므로 최근 9일을 매일 다시 만든다. 기준은 AD_MART.md에 있다.
"""

import json
import os
from argparse import ArgumentParser
from collections import Counter
from collections.abc import Iterable, Iterator
from datetime import UTC, date, datetime, timedelta

from ad_performance import LARGE_RATIO, MAX_NTH, REPEAT_CLICK, VIEW_MS, VIEW_RATIO
from daily import FAKE_IDS, SIMULATED, bounds, fake, insert, recorded, show, utcnow, yesterday
from lake import CLEAN, KEEP_DAYS, MART, RAW_ROOT, Lake
from lake_daily import days_between, save_checks
from silver import require
from sqlalchemy import bindparam, create_engine, text
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.exc import SQLAlchemyError

JOB = "ad_mart"
WINDOW_DAYS = 7  # 기획서 4.15: 클릭 뒤 이 안의 팔로우와 좋아요가 전환이다.
# 자정 직전에 내보낸 광고는 다음 날 눌릴 수 있다. 그 클릭의 7일까지 기다린다.
SETTLE_DAYS = WINDOW_DAYS + 1
# 노출 토큰의 수명과 같다. 이보다 늦은 좋아요, 저장, 댓글은 광고를 보고 한 것으로 치지 않는다.
REACT_MINUTES = 30
FACT = f"{MART}/fact_ad_impression"
EVENTS = f"{CLEAN}/ad_events"
LEDGER = f"{CLEAN}/ad_ledger"
CATALOG = f"{CLEAN}/ad_catalog"
MEDIA = f"{RAW_ROOT}/db_media_assets"

# DB 표의 하루 사본: 이름 → (열과 타입, 조회). 거래만 그날 것이고 나머지는 지금 있는 것 전부다.
COPIES = {
    "db_ad_transactions": (
        "id BIGINT, advertiser_id BIGINT, type STRING, amount BIGINT, balance_after BIGINT, "
        "campaign_id BIGINT, creative_id BIGINT, impression_id STRING, reverses_id BIGINT, "
        "reversed_impression_id STRING, created_at TIMESTAMP",
        # 취소에는 노출 번호가 없다. 원래 과금이 사본에서 지워진 뒤에도 이어지게 함께 읽는다.
        "SELECT t.id, t.advertiser_id, t.type, t.amount, t.balance_after, t.campaign_id, "
        "t.creative_id, t.impression_id, t.reverses_id, "
        "o.impression_id AS reversed_impression_id, t.created_at "
        "FROM tmi_ads.ad_transactions t "
        "LEFT JOIN tmi_ads.ad_transactions o ON o.id = t.reverses_id "
        "WHERE t.created_at >= :start AND t.created_at < :end",
    ),
    "db_ad_creatives": (
        "id BIGINT, ad_group_id BIGINT, headline STRING, body STRING, media_id BIGINT, "
        "landing_type STRING, landing_post_id BIGINT, link_type STRING, enabled BOOLEAN, "
        "review_status STRING, version INT",
        "SELECT id, ad_group_id, headline, body, media_id, landing_type, landing_post_id, "
        "link_type, enabled, review_status, version FROM tmi_ads.ad_creatives",
    ),
    "db_ad_groups": (
        "id BIGINT, campaign_id BIGINT, placement STRING, frequency_cap_daily INT, "
        "use_interest BOOLEAN, status STRING",
        "SELECT id, campaign_id, placement, frequency_cap_daily, use_interest, status "
        "FROM tmi_ads.ad_groups",
    ),
    "db_ad_campaigns": (
        "id BIGINT, advertiser_id BIGINT, objective STRING, bid_type STRING, bid_amount INT, "
        "daily_budget INT, total_budget INT, status STRING, review_status STRING",
        "SELECT id, advertiser_id, objective, bid_type, bid_amount, daily_budget, total_budget, "
        "status, review_status FROM tmi_ads.ad_campaigns",
    ),
    "db_advertisers": (
        "id BIGINT, profile_user_id BIGINT, status STRING",
        "SELECT id, profile_user_id, status FROM tmi_ads.advertisers",
    ),
}
SNAPSHOTS = tuple(name for name in COPIES if name != "db_ad_transactions")

LEDGER_SQL = """
SELECT id AS transaction_id, type AS transaction_type, -amount AS charged_amount,
       coalesce(impression_id, reversed_impression_id) AS impression_id,
       creative_id, campaign_id, advertiser_id, created_at AS occurred_at
FROM db_ad_transactions WHERE type IN ('click_charge', 'click_reversal')
"""
CATALOG_SQL = """
SELECT c.id AS creative_id, c.version AS creative_version, c.ad_group_id, g.campaign_id,
       p.advertiser_id, a.profile_user_id AS advertiser_user_id,
       c.landing_type, c.landing_post_id, CASE WHEN c.landing_type = 'url' THEN c.link_type END
       AS link_type, length(c.headline) AS headline_length, length(c.body) AS body_length,
       m.storage_key AS image_key, g.placement, g.use_interest AS is_interest_targeted,
       g.frequency_cap_daily, p.objective, p.bid_type, p.bid_amount, p.daily_budget,
       p.total_budget, c.enabled AS is_enabled, c.review_status, g.status AS group_status,
       p.status AS campaign_status, a.status AS advertiser_status,
       current_timestamp() AS snapshot_at
FROM db_ad_creatives c JOIN db_ad_groups g ON g.id = c.ad_group_id
JOIN db_ad_campaigns p ON p.id = g.campaign_id JOIN db_advertisers a ON a.id = p.advertiser_id
LEFT JOIN db_media_assets m ON m.id = c.media_id
"""

# 유효 노출, 무효 클릭, 본 횟수의 기준은 ad_performance.py와 같다.
FACT_SQL = f"""
WITH served AS (
  SELECT * FROM (
    SELECT impression_id, creative_id, campaign_id, user_id, occurred_at AS served_at, dt,
           placement, slot_index, match_reason, is_personalized, false AS is_recovered,
           row_number() OVER (PARTITION BY impression_id ORDER BY occurred_at, event_id) AS copy
    FROM ads WHERE event_type = 'ad.served') WHERE copy = 1
), exposed AS (
  SELECT *, row_number() OVER (
      PARTITION BY creative_id, viewer, to_date(exposed_at + INTERVAL 9 HOURS)
      ORDER BY exposed_at, impression_id) AS nth
  FROM (
    SELECT impression_id, min(creative_id) AS creative_id, min(viewer) AS viewer,
           min(occurred_at) AS exposed_at, min_by(surface, occurred_at) AS surface,
           min_by(feed_position, occurred_at) AS feed_position, sum(visible_ms) AS visible_ms,
           bool_or(max_continuous_ms >= {VIEW_MS} AND max_visible_ratio >= {VIEW_RATIO}) AS is_half,
           bool_or(max_continuous_ms >= {VIEW_MS} AND max_visible_ratio >= {LARGE_RATIO})
             AS is_large
    FROM ads WHERE event_type = 'ad.exposed' GROUP BY impression_id)
), reported AS (
  SELECT DISTINCT impression_id FROM ads WHERE event_type = 'ad.viewed'
), pressed AS (
  SELECT impression_id, user_id, creative_id, occurred_at,
         row_number() OVER (PARTITION BY impression_id ORDER BY occurred_at, event_id) AS copy,
         count(*) OVER (PARTITION BY impression_id) AS click_count,
         lag(occurred_at) OVER (
           PARTITION BY creative_id, viewer ORDER BY occurred_at, impression_id) AS before
  FROM ads WHERE event_type = 'ad.clicked'
), paid AS (
  SELECT impression_id, sum(charged_amount) AS charged_amount,
         bool_or(transaction_type = 'click_reversal') AS is_reversed
  FROM ledger GROUP BY impression_id
), clicked AS (
  SELECT p.impression_id, p.user_id, p.creative_id, p.occurred_at AS clicked_at, p.click_count,
         CASE WHEN coalesce(m.is_reversed, false) THEN 'reversed'
              WHEN p.occurred_at < p.before + INTERVAL {REPEAT_CLICK.seconds} SECONDS
              THEN 'repeat' END AS invalid_reason
  FROM pressed p LEFT JOIN paid m ON m.impression_id = p.impression_id WHERE p.copy = 1
  UNION ALL
  -- 클릭 기록만 잃어버린 과금. 서버는 유효한 클릭에만 과금한다.
  SELECT l.impression_id, min(s.user_id), min(l.creative_id), min(l.occurred_at), 1,
         CASE WHEN bool_or(m.is_reversed) THEN 'reversed' END
  FROM ledger l JOIN paid m ON m.impression_id = l.impression_id
  LEFT JOIN served s ON s.impression_id = l.impression_id
  LEFT ANTI JOIN pressed p ON p.impression_id = l.impression_id
  WHERE l.transaction_type = 'click_charge' GROUP BY l.impression_id
), acts AS (
  SELECT event_id, occurred_at, user_id, 'follow' AS type, target_user_id AS target
  FROM relations WHERE relation_type = 'follow' AND is_added
  UNION ALL
  SELECT event_id, occurred_at, user_id, 'like', post_id
  FROM reactions WHERE reaction_type = 'like' AND is_added
), credited AS (
  -- 전환 하나는 그 앞의 마지막 유효 클릭 하나에만 붙인다.
  SELECT *, row_number() OVER (
      PARTITION BY a.event_id ORDER BY c.clicked_at DESC, c.impression_id) AS turn
  FROM (SELECT c.impression_id, c.user_id, c.clicked_at, k.advertiser_user_id, k.landing_post_id
        FROM clicked c JOIN catalog k USING (creative_id) WHERE c.invalid_reason IS NULL) c
  JOIN acts a ON a.user_id = c.user_id
   AND a.target = CASE a.type WHEN 'follow' THEN c.advertiser_user_id ELSE c.landing_post_id END
   AND a.occurred_at >= c.clicked_at
   AND a.occurred_at <= c.clicked_at + INTERVAL {WINDOW_DAYS} DAYS
), converted AS (
  SELECT impression_id, min(occurred_at) AS converted_at,
         min_by(type, struct(occurred_at, type)) AS conversion_type
  FROM credited WHERE turn = 1 GROUP BY impression_id
), recovered AS (
  -- 내보낸 기록만 잃어버린 노출. 빼면 거래 기록과 금액이 달라진다.
  SELECT l.impression_id, min(l.creative_id) AS creative_id, min(l.campaign_id) AS campaign_id,
         min(c.user_id) AS user_id, min(l.occurred_at) AS served_at, min(l.dt) AS dt,
         CAST(NULL AS STRING) AS placement, CAST(NULL AS INT) AS slot_index,
         CAST(NULL AS STRING) AS match_reason, CAST(NULL AS BOOLEAN) AS is_personalized,
         true AS is_recovered
  FROM ledger l LEFT ANTI JOIN served s ON s.impression_id = l.impression_id
  LEFT JOIN clicked c ON c.impression_id = l.impression_id
  WHERE l.transaction_type = 'click_charge' GROUP BY l.impression_id
), hidden AS (
  SELECT DISTINCT impression_id FROM (
    SELECT s.impression_id, row_number() OVER (
        PARTITION BY h.event_id ORDER BY s.served_at DESC, s.impression_id) AS turn
    FROM ads h JOIN served s ON s.user_id = h.user_id AND s.creative_id = h.creative_id
     AND s.served_at <= h.occurred_at AND s.served_at > h.occurred_at - INTERVAL 1 DAY
    WHERE h.event_type = 'ad.hidden') WHERE turn = 1
), elsewhere AS (
  -- 피드의 글 카드와, 그 카드에서 연 글 화면. 여기서 한 반응은 광고를 보고 한 것이 아니다.
  SELECT impression_id FROM post_exposures WHERE surface <> 'post_detail'
  UNION ALL
  SELECT impression_id FROM post_views WHERE from_impression_id IS NOT NULL
), responses AS (
  SELECT event_id, occurred_at, user_id, reaction_type AS type, post_id, impression_id
  FROM reactions WHERE is_added
  UNION ALL
  SELECT event_id, occurred_at, author_id, 'comment', post_id, impression_id
  FROM comment_changes WHERE event_type = 'comment.created'
), reacted AS (
  -- 반응 하나는 그 회원에게 보인 가장 가까운 앞의 광고 하나에만 붙인다.
  SELECT impression_id, bool_or(type = 'like') AS is_liked,
         bool_or(type = 'bookmark') AS is_bookmarked, bool_or(type = 'comment') AS is_commented
  FROM (
    SELECT s.impression_id, a.type, row_number() OVER (
        PARTITION BY a.event_id
        ORDER BY e.impression_id IS NULL, s.served_at DESC, s.impression_id) AS turn
    FROM responses a LEFT ANTI JOIN elsewhere o ON o.impression_id = a.impression_id
    JOIN catalog k ON k.landing_post_id = a.post_id
    JOIN served s ON s.creative_id = k.creative_id AND s.user_id = a.user_id
     AND s.served_at <= a.occurred_at
     AND s.served_at > a.occurred_at - INTERVAL {REACT_MINUTES} MINUTES
    LEFT JOIN exposed e ON e.impression_id = s.impression_id)
  WHERE turn = 1 GROUP BY impression_id
), guests AS (
  SELECT impression_id, bool_or(session_id LIKE '{SIMULATED}%') AS is_virtual
  FROM ads WHERE session_id IS NOT NULL GROUP BY impression_id
), base AS (
  SELECT impression_id, creative_id, campaign_id, user_id, served_at, dt, placement, slot_index,
         match_reason, is_personalized, is_recovered FROM served
  UNION ALL SELECT * FROM recovered
)
SELECT b.impression_id, b.creative_id, k.ad_group_id, b.campaign_id, k.advertiser_id, b.user_id,
       CASE WHEN b.user_id IS NULL THEN g.is_virtual ELSE v.is_virtual END AS is_virtual,
       b.served_at, b.placement, b.slot_index, b.match_reason, b.is_personalized, b.is_recovered,
       e.exposed_at, e.surface, e.feed_position, e.nth AS user_day_nth, e.visible_ms,
       e.impression_id IS NOT NULL AS is_exposed,
       coalesce(e.is_half OR (e.is_large AND r.impression_id IS NOT NULL), false) AS is_viewable,
       h.impression_id IS NOT NULL AS is_hidden,
       c.impression_id IS NOT NULL AS is_clicked,
       c.impression_id IS NOT NULL AND c.invalid_reason IS NULL AS is_valid_click,
       coalesce(c.click_count, 0) AS click_count, c.clicked_at, c.invalid_reason,
       CASE WHEN p.impression_id IS NOT NULL THEN p.charged_amount
            WHEN k.bid_type = 'cpc' THEN 0 END AS charged_amount,
       t.impression_id IS NOT NULL AS is_converted, t.conversion_type, t.converted_at,
       CASE WHEN b.dt IN ({{unsettled}}) THEN false
            WHEN c.impression_id IS NOT NULL AND c.invalid_reason IS NULL
            THEN c.clicked_at + INTERVAL {WINDOW_DAYS} DAYS <= TIMESTAMP'{{end}}'
            ELSE b.dt < DATE'{{newest}}' END AS is_conversion_final,
       coalesce(a.is_liked, false) AS is_liked,
       coalesce(a.is_bookmarked, false) AS is_bookmarked,
       coalesce(a.is_commented, false) AS is_commented,
       b.dt
FROM base b
LEFT JOIN catalog k ON k.creative_id = b.creative_id
LEFT JOIN exposed e ON e.impression_id = b.impression_id
LEFT JOIN reported r ON r.impression_id = b.impression_id
LEFT JOIN clicked c ON c.impression_id = b.impression_id
LEFT JOIN paid p ON p.impression_id = b.impression_id
LEFT JOIN converted t ON t.impression_id = b.impression_id
LEFT JOIN hidden h ON h.impression_id = b.impression_id
LEFT JOIN reacted a ON a.impression_id = b.impression_id
LEFT JOIN guests g ON g.impression_id = b.impression_id
LEFT JOIN members v ON v.user_id = b.user_id
"""
DAILY_SQL = """
SELECT creative_id, campaign_id, advertiser_id, is_virtual, count(*) AS served,
       count_if(is_exposed) AS exposed, count_if(is_viewable) AS viewable,
       count_if(is_valid_click) AS clicks,
       sum(click_count) - count_if(is_valid_click) AS invalid_clicks,
       count_if(is_converted) AS conversions, bool_and(is_conversion_final) AS is_conversion_final,
       count(DISTINCT CASE WHEN is_viewable THEN user_id END) AS reach,
       count_if(is_hidden) AS hides, sum(charged_amount) AS spend,
       count_if(is_converted AND conversion_type = 'follow') AS follow_conversions,
       count_if(is_converted AND conversion_type = 'like') AS like_conversions,
       count_if(invalid_reason = 'repeat') AS repeat_clicks,
       sum(click_count) - count_if(is_clicked) AS duplicate_clicks,
       count_if(invalid_reason = 'reversed') AS reversed_clicks,
       count_if(charged_amount > 0) AS net_charges, count_if(is_recovered) AS recovered,
       count_if(match_reason = 'interest') AS interest_matches,
       count_if(match_reason IN ('interest', 'general')) AS known_matches
FROM fact GROUP BY creative_id, campaign_id, advertiser_id, is_virtual
"""
FATIGUE_SQL = f"""
SELECT creative_id, is_virtual, least(user_day_nth, {MAX_NTH}) AS nth, count(*) AS exposed,
       count_if(is_viewable) AS viewable, percentile(visible_ms, 0.5) AS median_visible_ms
FROM fact WHERE is_exposed GROUP BY creative_id, is_virtual, least(user_day_nth, {MAX_NTH})
"""
TABLES = {"ad_daily": DAILY_SQL, "ad_fatigue_daily": FATIGUE_SQL}

# 화면이 읽는 숫자. activity_hourly의 metric은 ad_mart_<이름>, dimension은 real:17처럼 쓴다.
# 0은 넣지 않는다. 금액은 0과 모름(NULL)이 달라 0도 넣고, 모르면 행이 없다.
SHOWN = (
    *("served", "exposed", "viewable", "clicks", "conversions", "hides", "spend"),
    *("follow_conversions", "like_conversions", "net_charges", "recovered"),
    *("repeat_clicks", "duplicate_clicks", "reversed_clicks", "interest_matches", "known_matches"),
)
BANDS = ("first_exposed", "first_viewable", "later_exposed", "later_viewable")
LATER = 4  # 요청서 4 ADS-F3: 첫 노출과 4번째부터의 유효 노출률을 견준다.
DONE = "ad_mart_days"  # 광고가 하나도 없던 날과 만들지 않은 날을 구분하는 표지
SHOWN_COLUMNS = ("bucket_start", "metric", "dimension", "value", "is_provisional", "computed_at")
AUDIENCE = {False: "real", True: "virtual", None: "unknown"}
# 나중에 더한 열. 그 전에 저장한 날에는 없으므로 비워서 읽는다.
# N09: 관리자가 정책을 켰을 때만 본다. 몇 번 안 누른 회원의 클릭률은 우연일 수 있어 따지지 않는다.
MIN_CLICKS = 5
CLICKERS_SQL = f"""
SELECT * FROM (
  SELECT user_id, count_if(is_valid_click) AS clicks,
         count_if(is_viewable OR is_valid_click) AS seen,
         coalesce(sum(charged_amount), 0) AS spend,
         min(CASE WHEN is_valid_click THEN clicked_at END) AS first_at
  FROM fact WHERE user_id IS NOT NULL GROUP BY user_id) WHERE clicks >= {MIN_CLICKS}
"""
CLICK_POLICY = text(
    "SELECT id, threshold, severity, created_at FROM tmi_admin.detection_policies "
    "WHERE rule_code = 'N09' AND is_active = 1 AND target = 'user'"
)
KNOWN = text(
    "SELECT dedup_key FROM tmi_admin.moderation_incidents WHERE dedup_key IN :names"
).bindparams(bindparam("names", expanding=True))
OPEN = text(
    "INSERT INTO tmi_admin.moderation_incidents "
    "(source, policy_id, target_type, target_id, severity, status, dedup_key, hit_count, "
    "observed_value, threshold_value, evidence, first_event_at, detected_at) "
    "VALUES ('anomaly_rule', :policy, 'user', :user, :severity, 'open', :key, :clicks, "
    ":rate, :threshold, :evidence, :first, :now)"
)
ADDED = {"slot_index": "INT", "match_reason": "STRING", "is_personalized": "BOOLEAN"}
# 광고 이벤트 말고 함께 읽는 clean의 표와, 나중에 더해 옛날 자료에 없을 수 있는 열.
USED = {
    "relations": {},
    "reactions": {"impression_id": "STRING"},
    "comment_changes": {"impression_id": "STRING"},
    "post_exposures": {"impression_id": "STRING", "surface": "STRING"},
    "post_views": {"impression_id": "STRING", "from_impression_id": "STRING"},
}
# 반응을 붙이기 전에 만든 fact_ad_impression에는 없다.
REACTED = {"is_liked": "BOOLEAN", "is_bookmarked": "BOOLEAN", "is_commented": "BOOLEAN"}


# ---- DB ----


def utc(value):
    """시간대가 없으면 Spark가 서버의 시간대로 읽는다."""
    if isinstance(value, str):  # SQLite
        value = datetime.fromisoformat(value)
    return value.replace(tzinfo=UTC)


def typed(db: Connection, schema: str, query: str, span: dict | None = None) -> list[tuple]:
    """DB의 값을 Spark가 받는 타입으로 바꾼다."""
    kinds = [column.split()[1] for column in schema.split(", ")]
    read = {"TIMESTAMP": utc, "BOOLEAN": bool, "BIGINT": int, "INT": int}
    return [
        tuple(
            None if value is None else read.get(kind, str)(value)
            for kind, value in zip(kinds, row, strict=True)
        )
        for row in db.execute(text(query), span or {})
    ]


def fetch(engine: Engine, name: str, day: date) -> list[tuple]:
    start, end = (at.replace(tzinfo=None) for at in bounds(day))
    schema, query = COPIES[name]
    span = {"start": start, "end": end} if ":start" in query else {}
    with engine.connect() as db:
        return typed(db, schema, query, span)


def ledger_checks(engine: Engine, day: date) -> dict[str, int]:
    """거래 기록 자체가 맞는지. DQ-S05는 광고주 수, DQ-S06은 클릭 수다."""
    start, end = (at.replace(tzinfo=None) for at in bounds(day))
    with engine.connect() as db:
        return {
            "DQ-S05": db.scalar(
                text(
                    "SELECT COUNT(*) FROM (SELECT SUM(amount) AS total, MAX(id) AS last_id "
                    "FROM tmi_ads.ad_transactions GROUP BY advertiser_id) s "
                    "JOIN tmi_ads.ad_transactions t ON t.id = s.last_id "
                    "WHERE t.balance_after <> s.total"
                )
            ),
            "DQ-S06": db.scalar(
                text(
                    "SELECT COUNT(*) FROM tmi_ads.ad_clicks c "
                    "LEFT JOIN tmi_ads.ad_transactions t ON t.impression_id = c.impression_id "
                    "WHERE c.charged > 0 AND c.clicked_at >= :start AND c.clicked_at < :end "
                    "AND (t.id IS NULL OR t.amount <> -c.charged)"
                ),
                {"start": start, "end": end},
            ),
        }


def charges(engine: Engine, first: date, last: date) -> dict[str, tuple[date, int]]:
    """그 사이에 과금한 노출 → (과금한 날, last까지 취소를 뺀 금액). 표와 따로 DB에서 바로 센다."""
    query = text(
        "SELECT t.impression_id, t.created_at, t.amount, r.amount AS back "
        "FROM tmi_ads.ad_transactions t LEFT JOIN tmi_ads.ad_transactions r "
        "ON r.reverses_id = t.id AND r.created_at < :end "
        "WHERE t.type = 'click_charge' AND t.created_at >= :start AND t.created_at < :end"
    )
    span = {
        "start": bounds(first)[0].replace(tzinfo=None),
        "end": bounds(last)[1].replace(tzinfo=None),
    }
    with engine.connect() as db:
        return {
            row.impression_id: (
                (utc(row.created_at) + timedelta(hours=9)).date(),
                -int(row.amount) - int(row.back or 0),
            )
            for row in db.execute(query, span)
        }


def reversed_since(engine: Engine, day: date) -> date | None:
    """그날 취소한 과금 가운데 가장 오래된 것의 날짜. 표에서 그 클릭과 전환을 다시 정해야 한다."""
    start, end = (at.replace(tzinfo=None) for at in bounds(day))
    query = text(
        "SELECT MIN(o.created_at) FROM tmi_ads.ad_transactions t "
        "JOIN tmi_ads.ad_transactions o ON o.id = t.reverses_id "
        "WHERE t.type = 'click_reversal' AND t.created_at >= :start AND t.created_at < :end"
    )
    with engine.connect() as db:
        oldest = db.scalar(query, {"start": start, "end": end})
    return (utc(oldest) + timedelta(hours=9)).date() if oldest else None


def shown_rows(day: date, daily: Iterable[dict], fatigue: Iterable[dict]) -> list[dict]:
    """소재의 하루를 숫자 하나에 한 행으로 편다.

    소재 목록에 없던 기록이 섞이면 ad_daily에 같은 소재가 두 행일 수 있어 더한다.
    """
    base = {"bucket_start": bounds(day)[0].replace(tzinfo=None), "computed_at": utcnow()}
    found: Counter = Counter()
    provisional: dict[str, bool] = {}
    unknown = set()  # 금액을 모르는 행이 하나라도 있으면 그날 그 소재의 금액도 모른다.
    for row in daily:
        owner = f"{AUDIENCE[row['is_virtual']]}:{row['creative_id']}"
        provisional[owner] = provisional.get(owner, False) or not row["is_conversion_final"]
        if row["spend"] is None:
            unknown.add(owner)
        for name in SHOWN:
            if row[name] or (name == "spend" and row[name] is not None):
                found[owner, name] += int(row[name])
    for row in fatigue:
        band = "first" if row["nth"] == 1 else "later" if row["nth"] >= LATER else None
        if band:
            owner = f"{AUDIENCE[row['is_virtual']]}:{row['creative_id']}"
            for name in ("exposed", "viewable"):
                if row[name]:
                    found[owner, f"{band}_{name}"] += row[name]
    rows = [
        base
        | {"metric": f"ad_mart_{name}", "dimension": owner}
        | {"value": value, "is_provisional": provisional[owner]}
        for (owner, name), value in found.items()
        if name != "spend" or owner not in unknown
    ]
    done = {"metric": DONE, "dimension": "done", "value": len(rows), "is_provisional": False}
    return [*rows, base | done]


def publish(engine: Engine, day: date, rows: list[dict]) -> int:
    """화면이 읽는 그날의 숫자를 통째로 바꾼다. 다른 작업이 쓴 지표는 건드리지 않는다."""
    mine = text(
        "DELETE FROM tmi_admin.activity_hourly WHERE bucket_start = :bucket AND metric IN :names"
    ).bindparams(bindparam("names", expanding=True))
    names = [DONE, *(f"ad_mart_{name}" for name in (*SHOWN, *BANDS))]
    with engine.begin() as db:
        db.execute(mine, {"bucket": bounds(day)[0].replace(tzinfo=None), "names": names})
        insert(db, "activity_hourly", SHOWN_COLUMNS, rows)
    return len(rows)


def open_reviews(engine: Engine, day: date, rows: Iterable[dict]) -> int:
    """본 광고에 비해 많이 누른 회원을 검토 대기열에 한 번만 올린다. 과금은 바꾸지 않는다."""
    with engine.begin() as db:
        policy = db.execute(CLICK_POLICY).first()
        # 정책을 켜기 전에 끝난 날은 보지 않는다.
        if policy is None or utc(policy.created_at) >= bounds(day)[1]:
            return 0
        found = {
            f"{policy.id}:user:{row['user_id']}:{day}:0": row
            for row in rows
            if 100 * row["clicks"] >= policy.threshold * row["seen"]
        }
        known = set(db.scalars(KNOWN, {"names": list(found)})) if found else set()
        new = [
            {"key": key, "policy": policy.id, "user": row["user_id"], "severity": policy.severity}
            | {"clicks": row["clicks"], "rate": round(100 * row["clicks"] / row["seen"], 1)}
            | {"threshold": policy.threshold, "first": row["first_at"], "now": utcnow()}
            | {
                "evidence": json.dumps(
                    {"date": str(day), "seen": row["seen"], "spend": int(row["spend"])}
                )
            }
            for key, row in found.items()
            if key not in known
        ]
        if new:
            db.execute(OPEN, new)
    return len(new)


# ---- 날짜 ----


def first_day(day: date, reversed_on: date | None) -> date:
    """다시 만들 첫날. 취소가 있으면 그 클릭에 붙었던 전환이 옮겨 갈 수 있는 날까지 간다."""
    first = min(day, reversed_on or day) - timedelta(days=SETTLE_DAYS)
    return max(first, day - timedelta(days=KEEP_DAYS["clean"] - 2))


def media_day(day: date) -> date:
    """사진 위치를 찾을 첨부 사본의 날. 소재는 지금 것을 읽으므로 사진도 가장 새 사본에서 찾는다."""
    return max(day, yesterday())


def unsettled(days: list[date], newest: date, ready: set[date]) -> list[date]:
    """7일을 기다리는 사이에 정리하지 못한 날이 있어 전환이 빠졌을 수 있는 날."""
    return [
        day
        for day in days
        if any(
            past not in ready
            for past in days_between(day, min(newest, day + timedelta(days=SETTLE_DAYS)))
        )
    ]


def money_gap(wanted: dict[str, tuple[date, int]], found: dict[str, tuple[date, int]]) -> Counter:
    """날짜별로 거래 기록과 표가 어긋난 금액의 합. 서로 상쇄되지 않게 노출마다 견준다."""
    gap: Counter = Counter()
    for impression in wanted.keys() | found.keys():
        day, amount = found.get(impression) or wanted[impression]
        other = wanted.get(impression, (day, 0))[1] if impression in found else 0
        gap[day] += abs(amount - other)
    return gap


# ---- Spark ----


def widened(lake: Lake, table: str, days: list[date], added: dict[str, str]):
    """나중에 더한 열이 없는 날도 함께 읽는다. 없는 값은 NULL이다."""
    from pyspark.sql import functions as F

    frame = lake.read(table, days, merge=True)
    for name, kind in added.items():
        if name not in frame.columns:
            frame = frame.withColumn(name, F.lit(None).cast(kind))
    return frame


def copy(spark, lake: Lake, engine: Engine, days: list[date], day: date) -> None:
    """아직 없는 날의 거래와, 그날의 소재 정보를 저장한다.

    소재 정보는 지난 값을 되살릴 수 없어 이미 있으면 바꾸지 않는다.
    """

    def save(name: str, past: date) -> None:
        schema, _ = COPIES[name]
        frame = spark.createDataFrame(fetch(engine, name, past), schema)
        lake.write(frame, f"{RAW_ROOT}/{name}", past)
        lake.read(f"{RAW_ROOT}/{name}", [past]).createOrReplaceTempView(name)

    for past in days:
        if not lake.has(LEDGER, past):
            save("db_ad_transactions", past)
            lake.write(spark.sql(LEDGER_SQL), LEDGER, past)
    if not lake.has(CATALOG, day):
        for name in SNAPSHOTS:
            save(name, day)
        lake.read(MEDIA, [media_day(day)]).createOrReplaceTempView("db_media_assets")
        lake.write(spark.sql(CATALOG_SQL), CATALOG, day)


def impressions(spark, lake: Lake, first: date, last: date, newest: date, ready: set[date]):
    """first의 전날부터 last까지 내보낸 광고. 그 뒤의 클릭과 전환은 newest까지 본다."""
    from pyspark.sql import functions as F

    until = min(newest, last + timedelta(days=SETTLE_DAYS))
    days = days_between(first - timedelta(days=1), until)
    real = f"NOT {fake()} AND coalesce(user_id, 0) < {FAKE_IDS}"
    ads = (
        widened(lake, EVENTS, days, ADDED)
        .where(real)
        .withColumn("viewer", F.expr("coalesce(string(user_id), session_id)"))
    )
    ads.cache().createOrReplaceTempView("ads")
    for name, added in USED.items():
        widened(lake, f"{CLEAN}/{name}", days, added).createOrReplaceTempView(name)
    # 취소는 며칠 뒤에도 생긴다. 과금은 newest까지 모두 읽는다.
    paid = lake.read(LEDGER, days_between(first - timedelta(days=1), newest))
    paid.createOrReplaceTempView("ledger")
    # 소재가 속한 곳은 바뀌지 않는다. 반응을 모으는 글은 처음 내보낼 때 생겨 가장 새 것을 쓴다.
    known = days_between(first - timedelta(days=1), max(newest, yesterday()))
    lake.read(CATALOG, known).createOrReplaceTempView("catalogs")
    spark.sql(
        "SELECT latest.* FROM (SELECT max_by(struct(*), dt) AS latest FROM catalogs "
        "GROUP BY creative_id)"
    ).createOrReplaceTempView("catalog")
    # 서버가 남긴 기록에는 session_id가 없다. 같은 회원의 화면 기록에서 가상 회원인지 안다.
    seen = ads.where("session_id IS NOT NULL").select("user_id", "session_id")
    for name in ("post_exposures", "post_views"):
        seen = seen.unionByName(spark.table(name).select("user_id", "session_id"))
    seen.where("user_id IS NOT NULL").groupBy("user_id").agg(
        F.expr(f"bool_or(session_id LIKE '{SIMULATED}%')").alias("is_virtual")
    ).createOrReplaceTempView("members")
    holes = unsettled(days_between(first - timedelta(days=1), last), newest, ready)
    query = FACT_SQL.format(
        unsettled=", ".join(f"DATE'{hole}'" for hole in holes) or "NULL",
        end=bounds(newest)[1].strftime("%Y-%m-%d %H:%M:%S"),
        newest=newest,
    )
    return spark.sql(query).where(F.col("dt") <= F.lit(last)), ads


def build(
    spark, lake: Lake, engine: Engine, day: date, newest: date
) -> Iterator[tuple[date, dict[str, int]]]:
    """날마다 검사하고, 통과한 날의 표만 바꾼다."""
    from pyspark.sql import functions as F

    first = first_day(day, reversed_since(engine, day))
    ready = {past for past in days_between(first, newest) if lake.has(EVENTS, past)}
    copy(spark, lake, engine, days_between(first - timedelta(days=1), newest), day)
    require(lake, engine, day, EVENTS)  # 소재 사본은 나중에 다시 뜰 수 없어 먼저 저장한다.
    frame, ads = impressions(spark, lake, first, day, newest, ready)
    frame = frame.cache()
    counted = frame.groupBy("dt").agg(
        F.count("*").alias("n"), F.countDistinct("impression_id").alias("keys")
    )
    twice = {row.dt: row.n - row["keys"] for row in counted.collect()}
    found = {
        row.impression_id: (row.dt, row.charged_amount)
        for row in frame.where("charged_amount <> 0 OR invalid_reason = 'reversed'")
        .select("impression_id", "dt", "charged_amount")
        .collect()
    }
    gap = money_gap(charges(engine, first - timedelta(days=1), newest), found)
    broken, unpublished = {}, []
    for past in sorted(ready):
        if past > day:
            continue
        observed = {"DQ-U05": twice.get(past, 0), "DQ-S09": gap[past]}
        if failed := save_checks(engine, past, observed):
            broken[past] = failed
            continue
        lake.write(frame.where(F.col("dt") == F.lit(past)).drop("dt"), FACT, past)
        lake.read(FACT, [past]).createOrReplaceTempView("fact")
        made = {"fact_ad_impression": spark.table("fact").count()}
        for name, query in TABLES.items():
            lake.write(spark.sql(query), f"{MART}/{name}", past)
            made[name] = lake.read(f"{MART}/{name}", [past]).count()
        saved = [lake.read(f"{MART}/{name}", [past]).collect() for name in TABLES]
        shown = shown_rows(past, *([row.asDict() for row in rows] for rows in saved))
        try:
            made["activity_hourly"] = publish(engine, past, shown)
            clickers = [row.asDict() for row in spark.sql(CLICKERS_SQL).collect()]
            if reviews := open_reviews(engine, past, clickers):
                made["moderation_incidents"] = reviews
        except SQLAlchemyError as error:  # 표는 이미 바꿨다. 나머지 날도 만들고 끝에서 알린다.
            print(f"{past}: 화면용 숫자나 검토 대상을 저장하지 못했습니다({type(error).__name__}).")
            unpublished.append(str(past))
        yield past, made
    frame.unpersist()
    ads.unpersist()
    if broken:
        raise SystemExit(f"중요한 검사가 실패해 광고 표를 바꾸지 않았습니다: {broken}")
    if unpublished:  # 실패로 끝내야 다시 실행한다. 그때 같은 날을 다시 쓴다.
        raise SystemExit(f"화면용 숫자를 저장하지 못한 날이 있습니다: {unpublished}")


def run_day(spark, lake: Lake, engine: Engine, day: date) -> Iterator[tuple[date, dict[str, int]]]:
    # 소재 정보는 한 번 저장하면 바꾸지 않는다. 사진 위치가 빈 채로 남지 않게 먼저 본다.
    if not lake.has(CATALOG, day) and not lake.has(MEDIA, media_day(day)):
        raise SystemExit(f"{media_day(day)}의 첨부 사본이 없습니다. db_daily를 먼저 실행하세요.")
    if save_checks(engine, day, ledger_checks(engine, day)):
        raise SystemExit("거래 기록의 합계와 잔액이 달라 광고 표를 바꾸지 않았습니다.")
    # 지난날을 다시 만들 때도 그 뒤에 온 클릭과 전환을 모두 본다.
    after = days_between(day, max(day, yesterday()))
    newest = max((past for past in after if lake.has(EVENTS, past)), default=day)
    yield from build(spark, lake, engine, day, newest)
    copies = [f"{RAW_ROOT}/{name}" for name in COPIES]
    for table in [*copies, LEDGER, CATALOG, FACT, *(f"{MART}/{name}" for name in TABLES)]:
        if old := lake.prune(table, day):
            print(f"{table}: 보존 기간이 지난 {len(old)}일을 지웠습니다.")


def session(name: str):
    from pyspark.sql import SparkSession

    spark = (
        SparkSession.builder.appName(name)
        .config("spark.sql.session.timeZone", "UTC")
        .config("spark.sql.shuffle.partitions", "4")
        .getOrCreate()
    )
    spark.sparkContext.setLogLevel("WARN")
    return spark


def main() -> None:
    parser = ArgumentParser(description=__doc__.splitlines()[0])
    last = yesterday()
    parser.add_argument(
        "--date", type=date.fromisoformat, default=last, help="한국 시간 날짜. 없으면 어제"
    )
    day = parser.parse_args().date
    if day > last:
        raise SystemExit("아직 끝나지 않은 날은 계산하지 않습니다.")
    engine = create_engine(os.environ["ANALYTICS_DATABASE_URL"])
    with recorded(engine, JOB, day) as run:
        spark = session(f"tmi-ad-mart {day}")
        started = utcnow()
        for past, made in run_day(spark, Lake(spark, os.environ["LAKE_DIR"]), engine, day):
            run["rows"] += sum(made.values())
            show(past, made)
        print(f"{(utcnow() - started).seconds}초 걸렸습니다.")
        spark.stop()


if __name__ == "__main__":
    main()
