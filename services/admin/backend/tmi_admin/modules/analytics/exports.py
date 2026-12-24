import csv
from io import StringIO

from fastapi import Response

from tmi_admin.modules.accounts.models import User
from tmi_admin.modules.analytics import keywords, members, retention
from tmi_admin.modules.analytics.buckets import series
from tmi_admin.modules.posts.models import Comment, Post


def rows(db, w, metric, role):
    if metric == "retention":
        yield ["가입일(KST)", "가입자", "경과일", "재방문", "재방문율(%)", "확정"]
        for row in retention.report(db, w, role)["cohorts"]:
            for day, cell in row["days"].items():
                yield [
                    row["date"],
                    row["size"],
                    day,
                    cell["retained"],
                    cell["rate"],
                    int(cell["final"]),
                ]
    elif metric == "traffic":
        yield ["요일(월=1)", "시간(KST)", "최대 활동자"]
        for index, line in enumerate(members.report(db, w, role)["heat"], 1):
            for hour, value in enumerate(line):
                yield [index, hour, value]
    elif metric == "search":
        yield ["순위", "검색 수", "비교 기간", "무결과", "클릭"]
        for index, item in enumerate(keywords.report(db, w, role)["items"], 1):
            yield [index, item["volume"], item["before"], item["empty"], item["clicks"]]
    else:
        col = {"joins": User, "posts": Post, "comments": Comment}[metric].created_at
        yield ["구간(KST)", metric, "비교 기간"]
        for row in series(db, w, col):
            yield [row["label"], row["value"], row["previous"]]


def download(db, w, metric, role):
    stream = StringIO(newline="")
    csv.writer(stream).writerows(rows(db, w, metric, role))
    return Response(
        stream.getvalue().encode("utf-8-sig"),
        media_type="text/csv",
        headers={
            "Content-Disposition": f'attachment; filename="tmi-{metric}.csv"',
            "Cache-Control": "no-store",
        },
    )
