"""Spark가 완료한 광고 Parquet를 읽는다. 원본 회원·노출 번호는 응답에 넣지 않는다."""

from datetime import date, timedelta
from pathlib import Path
from typing import Literal

import duckdb

from tmi_admin.core.config import settings
from tmi_admin.modules.ads.admin.report import Level

Audience = Literal["real", "virtual", "unknown"]
GROUPS = {
    "advertiser": "advertiser_id",
    "campaign": "campaign_id",
    "group": "ad_group_id",
    "creative": "creative_id",
}
AUDIENCES = {"real": False, "virtual": True, "unknown": None}


def _ratio(a, b, scale=100):
    return round(a * scale / b, 2) if a is not None and b else None


def _metrics(row, complete):
    row["ctr"] = _ratio(row["clicks"], row["viewable"])
    row["frequency"] = _ratio(row.pop("member_views"), row["reach"], 1)
    row["match_rate"] = _ratio(row["matched"], row["known"])
    row["hide_rate"] = _ratio(row["hides"], row["exposed"])
    row["final"] = bool(complete and row["final"])
    row["cvr"] = _ratio(row["conversions"], row["clicks"])
    row["cpa"] = _ratio(row["spend"], row["conversions"], 1)
    row["cpc"] = _ratio(row["spend"], row["clicks"], 1)
    first, later = row.pop("first_seen"), row.pop("later_seen")
    early, late = row.pop("first_valid"), row.pop("later_valid")
    row["fatigue_drop"] = None
    if complete and min(first, later) >= 50 and early:
        row["fatigue_drop"] = round(100 * (1 - late * first / (early * later)), 1)
    return row


def _files(root, first, last):
    paths, missing = [], []
    for i in range((last - first).days + 1):
        day = first + timedelta(days=i)
        part = Path(root) / "fact_ad_impression" / f"dt={day}"
        files = list(part.glob("part-*.parquet"))
        if files and (part / "_SUCCESS").is_file():
            paths.extend(map(str, files))
        else:
            missing.append(str(day))
    return paths, missing


SQL = """
WITH base AS (
 SELECT *, CASE WHEN user_id IS NOT NULL THEN
   count(*) FILTER(WHERE is_viewable) OVER(PARTITION BY campaign_id,user_id) END AS views,
   CASE WHEN user_id IS NOT NULL THEN
   count(*) FILTER(WHERE is_valid_click) OVER(PARTITION BY campaign_id,user_id) END AS hits
 FROM read_parquet(?, union_by_name=true)
 WHERE is_virtual IS NOT DISTINCT FROM ?::BOOLEAN
)
SELECT grouping({key}) AS overall, {key} AS id, count(*) AS served,
 count_if(is_exposed) AS exposed, count_if(is_viewable) AS viewable,
 count_if(is_viewable AND user_id IS NOT NULL) AS member_views,
 count(DISTINCT user_id) FILTER(WHERE is_viewable) AS reach,
 sum(click_count) AS recorded_clicks, count_if(is_valid_click) AS clicks,
 sum(click_count) - count_if(is_valid_click) AS invalid,
 count_if(invalid_reason='repeat') AS repeated, count_if(invalid_reason='reversed') AS reversed,
 count_if(is_exposed AND user_day_nth=1) AS first_seen,
 count_if(is_exposed AND user_day_nth>=4) AS later_seen,
 count_if(is_viewable AND user_day_nth=1) AS first_valid,
 count_if(is_viewable AND user_day_nth>=4) AS later_valid,
 CASE WHEN count(charged_amount)=count(*) THEN count_if(charged_amount>0) END AS net_charges,
 CASE WHEN count(charged_amount)=count(*) THEN sum(charged_amount) END AS spend,
 count_if(is_converted) AS conversions, bool_and(is_conversion_final) AS final,
 count_if(is_hidden) AS hides, count_if(match_reason='interest') AS matched,
 count_if(match_reason IN ('interest','general')) AS known,
 count_if(is_recovered) AS recovered,
 count(DISTINCT user_id) FILTER(WHERE views>=20 AND hits*2>=views) AS review_count
FROM base GROUP BY GROUPING SETS (({key}), ())
ORDER BY served DESC, id
"""


def read(first: date, last: date, level: Level, audience: Audience):
    root = settings.ad_mart_root
    if not root:
        return {"state": "unconfigured"}
    try:
        if not Path(root).is_dir():
            return {"state": "unavailable"}
        paths, missing = _files(root, first, last)
        if not paths:
            return {"state": "missing", "missing_days": missing}
        with duckdb.connect(
            config={"threads": 2, "memory_limit": "256MB", "temp_directory": ""}
        ) as conn:
            result = conn.execute(SQL.format(key=GROUPS[level]), [paths, AUDIENCES[audience]])
            names = [col[0] for col in result.description]
            rows = [dict(zip(names, values, strict=True)) for values in result.fetchall()]
    except (duckdb.Error, OSError):
        return {"state": "unavailable"}
    total = next(row for row in rows if row["overall"])
    return {
        "state": "partial" if missing else "ready",
        "missing_days": missing,
        "total": _metrics(total, not missing) if total["served"] else None,
        "rows": [_metrics(row, not missing) for row in rows if not row["overall"]],
    }
