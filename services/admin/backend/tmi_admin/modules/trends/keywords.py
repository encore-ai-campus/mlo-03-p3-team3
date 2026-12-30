"""TR02. 시간별 집계과 기존 일별 결과를 별도 경로로 읽는다."""

import unicodedata
from datetime import datetime, timedelta
from math import log

from sqlalchemy import Date, DateTime, or_, select, text
from sqlalchemy.exc import SQLAlchemyError

from tmi_admin.db.base import utcnow
from tmi_admin.modules.analytics import search_rank_source
from tmi_admin.modules.posts.models import Hashtag
from tmi_admin.modules.search.models import SearchKeyword
from tmi_admin.modules.trends.models import ContentTagHourly
from tmi_admin.modules.trends.service import PRIVATE, stamp

HOUR = timedelta(hours=1)
DAY = 24 * HOUR
KST = 9 * HOUR


def allowed(word):
    return word and not PRIVATE.search(unicodedata.normalize("NFKC", word))


def tag_hours(db, start, end):
    tag = ContentTagHourly
    query = (
        select(
            tag.bucket_start,
            tag.tag_id.label("keyword_id"),
            tag.posts.label("searches"),
            tag.unique_authors.label("unique_searchers"),
            tag.computed_at,
            tag.is_provisional,
            Hashtag.name.label("word"),
        )
        .outerjoin(Hashtag, Hashtag.id == tag.tag_id)
        .where(
            tag.bucket_start >= start,
            tag.bucket_start < end,
            or_(tag.tag_id == 0, Hashtag.review_status == "approved"),
        )
    )
    return db.execute(query).mappings().all()


def hourly(db, source, start, end):
    rows = (
        tag_hours(db, start, end)
        if source == "content"
        else search_rank_source.read(db, start, end)
    )
    if rows is None:
        return None
    slots = {
        r["bucket_start"]: {
            "state": "provisional" if r["is_provisional"] else "final",
            "time": r["computed_at"],
            "terms": {},
        }
        for r in rows
        if r["keyword_id"] == 0
    }
    for r in rows:
        slot = slots.get(r["bucket_start"])
        if not slot or not r["keyword_id"]:
            continue
        if slot["time"] != r["computed_at"] or (slot["state"] == "provisional") != bool(
            r["is_provisional"]
        ):
            raise ValueError("처리 표지와 집계가 다릅니다.")
        if 0 < r["unique_searchers"] < 5 and r["word"]:
            slot.setdefault("protected", set()).add(r["word"])
        if r["unique_searchers"] >= 5 and allowed(r["word"]):
            slot["terms"][r["word"]] = (r["searches"], r["unique_searchers"], None)
    return slots


def daily(db, source, start, end):
    # KST 0시는 이 표에서 하루 전체다. 최근 실패 시 이전 결과를 확정으로 보이지 않는다.
    jobs = text("""SELECT partition_dt,status,ended_at FROM tmi_admin.pipeline_runs WHERE id IN
      (SELECT MAX(id) FROM tmi_admin.pipeline_runs WHERE job='trend_daily'
       AND partition_dt BETWEEN :first AND :last GROUP BY partition_dt)""").columns(
        partition_dt=Date, ended_at=DateTime
    )
    slots = {}
    for r in db.execute(jobs, {"first": (start + KST).date(), "last": (end + KST - DAY).date()}):
        at = datetime.combine(r.partition_dt, datetime.min.time()) - KST
        state = "error" if r.status == "failed" else "missing"
        if r.status == "success" and r.ended_at:
            state = "final"
        slots[at] = {"state": state, "time": r.ended_at if state == "final" else None, "terms": {}}
    query = text("""SELECT bucket_start,term,doc_count,unique_authors,tfidf_score,is_provisional
         FROM tmi_admin.trend_keywords_hourly
         WHERE source=:source AND bucket_start>=:start AND bucket_start<:end
           AND unique_authors>=5""").columns(bucket_start=DateTime)
    rows = db.execute(query, {"source": source, "start": start, "end": end}).all()
    model, col = (
        (Hashtag, Hashtag.name)
        if source == "content"
        else (SearchKeyword, SearchKeyword.normalized)
    )
    words = list({r.term for r in rows if allowed(r.term)})
    approved = set()
    for first in range(0, len(words), 500):
        approved.update(
            db.scalars(
                select(col).where(
                    model.review_status == "approved", col.in_(words[first : first + 500])
                )
            )
        )
    for r in rows:
        slot = slots.get(r.bucket_start)
        if slot and slot["time"] and r.term in approved:
            if r.is_provisional:
                slot["state"] = "provisional"
            slot["terms"][r.term] = (r.doc_count, r.unique_authors, float(r.tfidf_score))
    return slots


def align(at, step):
    midnight = (at + KST).replace(hour=0, minute=0, second=0, microsecond=0) - KST
    return midnight + ((at - midnight) // step) * step


def describe(source, at, step, slots):
    slot = slots.get(at)
    if not slot:
        return []
    past = [slots.get(at - n * step) for n in range(1, 5)]
    history = [s["terms"] for s in past if s and s["time"]]
    before = past[0]
    items = []
    for word, (count, authors, score) in slot["terms"].items():
        prior = before["terms"].get(word) if before and before["time"] else None
        growth = None
        status = "insufficient"
        if prior and prior[0] >= 10:
            growth = round((count - prior[0]) / prior[0], 10)
            status = "rising" if count - prior[0] >= 5 else "steady"
        elif before and before["time"] and not prior and source == "search" and step == HOUR:
            # 시간 순위 표에만 공개 전 소수 표본도 남아 있어 0건과 구별 가능하다.
            if word not in before.get("protected", set()):
                status = "new"
        if score is None:
            seen = sum(word in terms for terms in history)
            score = round(count * (1 + log((1 + len(history)) / (1 + seen))), 10)
        items.append(
            {
                "term": word,
                "source": source,
                "bucket_start": stamp(at),
                "doc_count": count,
                "unique_authors": authors,
                "growth_rate": growth,
                "tfidf_score": score,
                "status": status,
                "topic_id": None,
            }
        )
    return items


def report(db, window, source, sort, limit):
    now = utcnow()
    step = DAY if window.unit == "day" else HOUR
    end = align(min(window.end, now), step)
    start = align(window.start, step)
    if start < window.start:
        start += step
    times = [start + i * step for i in range((end - start) // step)]
    sources = ("content", "search") if source == "both" else (source,)
    items, series = [], []
    states = []
    latest = []
    all_times = []
    field = {"growth": "growth_rate", "tfidf": "tfidf_score", "volume": "doc_count"}[sort]
    for name in sources:
        try:
            slots = (
                (daily if step == DAY else hourly)(db, name, start - 4 * step, end) if times else {}
            )
        except (SQLAlchemyError, ValueError):
            slots = None
        good = []
        for at in times:
            slot = (slots or {}).get(at)
            state = slot["state"] if slot else "error" if slots is None else "missing"
            rows = describe(name, at, step, slots) if slot else []
            rows.sort(
                key=lambda row: (
                    row[field] is None,
                    -(row[field] or 0),
                    -row["doc_count"],
                    row["term"],
                )
            )
            states.append(state)
            if slot and slot["time"]:
                good.append(at + step)
                all_times.append(slot["time"])
            series.append(
                {
                    "bucket_start": stamp(at),
                    "source": name,
                    "state": state,
                    "computed_at": stamp(slot["time"]) if slot else None,
                    "visible_terms": len(rows) if state in ("final", "provisional") else None,
                    "items": rows[:limit],
                }
            )
            if at + step == end:
                items.extend(rows[:limit])
        if good:
            latest.append(max(good))
    as_of = min(latest) if len(latest) == len(sources) else None
    lag = max(0, int((end - as_of).total_seconds())) if as_of else None
    state = "final"
    if "error" in states:
        state = "error"
    elif not all_times:
        state = "missing"
    elif "missing" in states:
        state = "partial"
    elif "provisional" in states:
        state = "provisional"
    items.sort(
        key=lambda row: (
            row[field] is None,
            -(row[field] or 0),
            -row["doc_count"],
            row["term"],
            row["source"],
        )
    )
    return {
        "items": items[:limit],
        "series": series,
        "granularity": "day" if step == DAY else "hour",
        "freshness": {
            "state": state,
            "as_of": stamp(as_of),
            "computed_at": stamp(max(all_times, default=None)),
            "lag_seconds": lag,
            "is_provisional": "provisional" in states,
            "expected_until": stamp(end),
        },
    }
