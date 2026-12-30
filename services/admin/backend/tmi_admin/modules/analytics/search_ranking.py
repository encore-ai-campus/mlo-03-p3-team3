"""순위용 분 단위 중복 제거 건수와 관심도. 품질 수치는 원래 검색 기준을 유지한다."""

from collections import defaultdict
from datetime import timedelta
from fractions import Fraction

from sqlalchemy.exc import SQLAlchemyError

from tmi_admin.core.errors import AppError, not_found
from tmi_admin.modules.analytics import search_rank_source

HOUR = timedelta(hours=1)
KST = 9 * HOUR
MINIMUM = 5


def windows(db, w):
    span = w.end - w.start
    if span % HOUR:
        raise AppError(422, "INVALID_PERIOD", "검색 통계는 1시간 단위로 조회하세요.")
    try:
        return _windows(db, w, span)
    except SQLAlchemyError as exc:
        raise AppError(503, "RANKING_UNAVAILABLE", "순위 집계를 읽을 수 없습니다.") from exc


def _windows(db, w, span):
    buckets = []
    for at in (w.end, w.previous_end):
        end = at.replace(minute=0, second=0, microsecond=0)
        start = end - span
        rows = search_rank_source.read(db, start, end)
        if rows is None:
            return "legacy", None
        if not buckets and not rows and not search_rank_source.initialized(db):
            return "uninitialized", None
        # 0번은 그 시각에 처리가 끝났다는 표지다. 검색어 행이 없어도 무검색과 구별된다.
        by_hour = defaultdict(dict)
        for row in rows:
            by_hour[row["bucket_start"]][row["keyword_id"]] = row
        buckets.append({start + i * HOUR: by_hour[start + i * HOUR] for i in range(span // HOUR)})
    return None, buckets


def summarize(hours):
    result = {}
    pending = False
    for values in hours:
        if 0 not in values:
            return "missing", {}
        pending |= bool(values[0]["is_provisional"])
        for key, row in values.items():
            if key == 0:
                continue
            item = result.setdefault(key, {"id": key, "word": row["word"], "volume": 0, "peak": 0})
            item["volume"] += row["searches"]
            item["peak"] = max(item["peak"], row["unique_searchers"])
    return ("provisional" if pending else "final"), result


def compare(prior, covered):
    if not covered:
        return "missing", None
    if prior is None:
        return "new", 0
    if prior["peak"] < MINIMUM:
        return "protected", None
    before = prior["volume"]
    return ("insufficient" if before < 10 else "available"), before


def report(windows, quality):
    current, previous = windows
    state, counts = summarize(current.values())
    previous_state, before_counts = summarize(previous.values())
    eligible = [r for r in counts.values() if r["peak"] >= MINIMUM]
    eligible.sort(key=lambda r: (-r["volume"], -r["peak"], r["word"]))
    items = []
    for item in eligible[:100]:
        key = item["id"]
        count = item["volume"]
        comparison, before = compare(before_counts.get(key), previous_state != "missing")
        raw = quality.get(item["word"], {})
        items.append(
            {
                "quality_state": "missing",
                "empty": None,
                "clicks": None,
                "zero_rate": None,
                "click_rate": None,
                "reaction_rate": None,
                **raw,
                "keyword_id": key,
                "word": item["word"],
                "volume": count,
                "raw_volume": raw.get("volume"),
                "hourly_peak": item["peak"],
                "before": before,
                "comparison_state": comparison,
                "rising": bool(before and before >= 10 and count - before >= 5),
                "growth": round(100 * (count - before) / before, 1)
                if comparison == "available"
                else None,
            }
        )
    return {
        "items": items,
        "available": state != "missing",
        "ranking_state": state,
        "comparison_period_state": previous_state,
    }


def interest_value(state, total, item):
    if state == "missing":
        return "missing", None
    if not total:
        return "empty", None
    if item and item["peak"] < MINIMUM:
        return "protected", None
    return state, Fraction(item["volume"] if item else 0, total)


def interest(db, w, keys):
    if len(set(keys)) != len(keys) or any(k <= 0 or k >= 2**64 for k in keys):
        raise AppError(422, "INVALID_KEYWORDS", "서로 다른 검색어를 1~3개 선택하세요.")
    _, data = windows(db, w)
    if data is None:
        raise AppError(503, "RANKING_UNAVAILABLE", "순위 집계를 읽을 수 없습니다.")
    current, previous = data
    _, eligible = summarize(current.values())
    if any(k not in eligible or eligible[k]["peak"] < MINIMUM for k in keys):
        raise not_found()
    points = []
    maximum = Fraction(0)
    for label, period in (("previous", previous), ("current", current)):
        groups = defaultdict(list)
        for at, hour in period.items():
            local = at + KST
            title = local.strftime("%Y-%m-%d" if w.unit == "day" else "%Y-%m-%d %H:00")
            groups[title].append(hour)
        for title, slots in groups.items():
            state, counts = summarize(slots)
            total = sum(item["volume"] for item in counts.values())
            values = []
            for key in keys:
                status, ratio = interest_value(state, total, counts.get(key))
                values.append({"state": status, "share": ratio, "index": None})
                if ratio is not None:
                    maximum = max(maximum, ratio)
            points.append({"period": label, "label": title, "values": values})
    for point in points:
        for value in point["values"]:
            ratio = value["share"]
            if ratio is not None:
                value["share"] = float(round(100 * ratio, 4))
                value["index"] = float(round(100 * ratio / maximum, 1)) if maximum else 0
    return {"terms": [eligible[key]["word"] for key in keys], "points": points}
