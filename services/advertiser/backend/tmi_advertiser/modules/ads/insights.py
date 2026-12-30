"""광고주 본인의 완료된 일별 Parquet만 집계한다."""

from datetime import date, timedelta
from pathlib import Path

import duckdb

from tmi_advertiser.core.config import settings

DAILY = """
SELECT creative_id, sum(served) AS served, sum(exposed) AS exposed,
 sum(viewable) AS viewable, sum(clicks) AS clicks, sum(hides) AS hides,
 sum(conversions) AS conversions, bool_and(is_conversion_final) AS final,
 CASE WHEN count(spend)=count(*) THEN sum(spend) END AS spend
FROM read_parquet(?) WHERE advertiser_id=? AND is_virtual=false
GROUP BY creative_id ORDER BY served DESC, creative_id
"""
FATIGUE = """
SELECT creative_id, least(nth,4) AS band, sum(exposed),sum(viewable)
FROM read_parquet(?) WHERE is_virtual=false AND creative_id IN (SELECT unnest(?))
 AND (nth=1 OR nth>=4) GROUP BY creative_id,band
"""


def _advice(bands):
    first, later = bands.get(1), bands.get(4)
    if not first or not later or min(first[0], later[0]) < 50 or not first[1]:
        return None
    drop = 1 - (later[1] / later[0]) / (first[1] / first[0])
    return {
        "drop_pct": round(drop * 100, 1),
        "review": later[1] * first[0] * 10 < first[1] * later[0] * 7,
    }


def read(advertiser_id: int, first: date, last: date):
    if not settings.ad_mart_root:
        return {"state": "unconfigured"}
    root = Path(settings.ad_mart_root)
    daily, fatigue, missing = [], [], []
    try:
        if not root.is_dir():
            return {"state": "unavailable"}
        for i in range((last - first).days + 1):
            day = first + timedelta(days=i)
            path = root / "ad_daily" / f"dt={day}"
            parts = list(path.glob("part-*.parquet"))
            if not parts or not (path / "_SUCCESS").is_file():
                missing.append(str(day))
                continue
            daily.extend(map(str, parts))
            path = root / "ad_fatigue_daily" / f"dt={day}"
            parts = list(path.glob("part-*.parquet"))
            if fatigue is not None and parts and (path / "_SUCCESS").is_file():
                fatigue.extend(map(str, parts))
            else:
                fatigue = None
        if not daily:
            return {"state": "missing", "missing_days": missing}
        with duckdb.connect(
            config={"threads": 2, "memory_limit": "256MB", "temp_directory": ""}
        ) as conn:
            result = conn.execute(DAILY, [daily, advertiser_id])
            names = [col[0] for col in result.description]
            items = {row[0]: dict(zip(names, row, strict=True)) for row in result.fetchall()}
            bands = {}
            if items and fatigue and not missing:
                for key, n, seen, valid in conn.execute(FATIGUE, [fatigue, list(items)]).fetchall():
                    bands.setdefault(key, {})[n] = (seen, valid)
    except (OSError, duckdb.Error):
        return {"state": "unavailable"}
    for key, item in items.items():
        item["final"] = bool(item["final"] and not missing)
        item["cvr"] = (
            round(100 * item["conversions"] / item["clicks"], 2) if item["clicks"] else None
        )
        item["cpa"] = (
            round(item["spend"] / item["conversions"], 2)
            if item["conversions"] and item["spend"] is not None
            else None
        )
        item["fatigue"] = _advice(bands.get(key, {}))
    return {
        "state": "partial" if missing else "ready",
        "missing_days": missing,
        "items": list(items.values()),
    }
