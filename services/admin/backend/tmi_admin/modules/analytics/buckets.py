from datetime import timedelta

from sqlalchemy import func, select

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


def series(db, w, col):
    hourly = w.unit == "hour"
    step = timedelta(hours=1) if hourly else timedelta(days=1)

    def load(start, end):
        grouped = {}
        if db.get_bind().dialect.name == "sqlite":
            key = func.strftime("%Y-%m-%d %H" if hourly else "%Y-%m-%d", col, "+9 hours")
        else:
            key = func.date_format(
                func.addtime(col, "09:00:00"), "%Y-%m-%d %H" if hourly else "%Y-%m-%d"
            )
        stmt = select(key, func.count()).where(col >= start, col < end).group_by(key)
        grouped.update(db.execute(stmt).all())
        t = (start + KST).replace(microsecond=0, second=0, minute=0)
        if not hourly:
            t = t.replace(hour=0)
        values = []
        while t < end + KST:
            label = t.strftime("%Y-%m-%d %H" if hourly else "%Y-%m-%d")
            values.append((label, grouped.get(label, 0)))
            t += step
        return values

    current = load(w.start, w.end)
    previous = load(w.previous_start, w.previous_end)
    return [
        {"label": label, "value": count, "previous": previous[i][1] if i < len(previous) else None}
        for i, (label, count) in enumerate(current)
    ]
