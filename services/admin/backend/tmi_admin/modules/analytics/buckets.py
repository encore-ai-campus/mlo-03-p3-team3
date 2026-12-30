from collections import Counter
from datetime import datetime, timedelta

from sqlalchemy import func, select

from tmi_admin.db.base import utcnow
from tmi_admin.modules.analytics.service import KST


def totals(db, w, models):
    result = {}
    for name, model in models.items():
        col = model.created_at
        stmt = select(func.count()).select_from(model)
        result[name] = {
            "value": db.scalar(stmt.where(col >= w.start, col < w.end)),
            "previous": db.scalar(stmt.where(col >= w.previous_start, col < w.previous_end)),
        }
    return result


# 막대 하나의 분 수
STEPS = {"minute": 1, "hour": 60, "day": 1440}


def series(db, w, col):
    minutes = STEPS[w.unit]
    step = timedelta(minutes=minutes)
    label = {"hour": "%Y-%m-%d %H", "day": "%Y-%m-%d"}.get(w.unit, "%Y-%m-%d %H:%M")
    if db.get_bind().dialect.name == "sqlite":
        key = func.strftime(label, col, "+9 hours")
    else:
        key = func.date_format(func.addtime(col, "09:00:00"), label.replace("%M", "%i"))

    def load(start, end):
        first = (start + KST).replace(second=0, microsecond=0)
        first -= timedelta(minutes=(first.hour * 60 + first.minute) % minutes)
        found = Counter()
        stmt = select(key, func.count()).where(col >= start, col < end).group_by(key)
        for name, count in db.execute(stmt):
            found[(datetime.strptime(name, label) - first) // step] += count
        # 올림 나눗셈: 조회 끝이 걸친 마지막 막대까지 포함한다.
        return [(first + n * step, found[n]) for n in range(-((first - end - KST) // step))]

    now = utcnow() + KST
    previous = load(w.previous_start, w.previous_end)
    return [
        {
            "label": at.strftime(label),
            "value": count,
            "previous": previous[i][1] if i < len(previous) else None,
            "provisional": at <= now < at + step,
        }
        for i, (at, count) in enumerate(load(w.start, w.end))
    ]
