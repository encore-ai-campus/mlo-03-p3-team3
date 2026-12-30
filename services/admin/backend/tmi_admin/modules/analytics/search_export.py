"""검색어·식별자 없이 공개 순위의 숫자와 고정 레이블만 내보낸다."""

import csv
from datetime import datetime, timedelta
from io import BytesIO, StringIO

from fastapi import Response

from tmi_admin.modules.analytics import keywords

HEADERS = [
    "순위",
    "검색 수",
    "비교 기간",
    "무결과",
    "클릭",
    "무결과율",
    "클릭률",
    "검색 후 반응률",
    "품질 집계",
    "시작(KST)",
    "종료 미포함(KST)",
    "순위 구분",
    "품질 검색 수",
    "품질 무결과",
    "클릭한 검색",
    "반응한 검색",
    "증가율",
]
STATUS = {"final": "확정", "provisional": "잠정", "missing": "미집계", "error": "조회 오류"}
RANKING = {"popular": "인기", "rising": "급상승", "new": "신규"}
PERCENT = {5, 6, 7, 16}
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def rows(db, w, role, ranking):
    items = keywords.report(db, w, role)["items"]
    if ranking == "rising":
        items = sorted((r for r in items if r["rising"]), key=lambda r: -r["growth"])
    elif ranking == "new":
        items = [r for r in items if r["before"] == 0]
    end = w.end.replace(minute=0, second=0, microsecond=0) + timedelta(hours=9)
    start = end - (w.end - w.start)
    for rank, r in enumerate(items, 1):
        state = r.get("quality_state", "missing")
        measured = state in ("final", "provisional")
        yield [
            rank,
            r["volume"],
            r["before"],
            r["empty"],
            r["clicks"] if measured else None,
            r["zero_rate"],
            r.get("click_rate"),
            r.get("reaction_rate"),
            STATUS[state],
            start,
            end,
            RANKING[ranking],
            r.get("quality_searches"),
            r.get("quality_zero_results"),
            r.get("clicked_searches"),
            r.get("reacted_searches"),
            r["growth"],
        ]


def csv_cell(column, value):
    if value is None:
        return ""
    if column in PERCENT:
        return f"{value:.1f}%"
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%d %H:%M")
    if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + value
    return value


def spreadsheet(records):
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill

    book = Workbook()
    sheet = book.active
    sheet.title = "검색 품질"
    sheet.append(HEADERS)
    sheet.freeze_panes = "B2"
    for cell in sheet[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="234457")
        sheet.column_dimensions[cell.column_letter].width = 23 if cell.column in (10, 11) else 18
    for i, record in enumerate(records, 2):
        for j, value in enumerate(record):
            if value is None:
                continue
            cell = sheet.cell(i, j + 1, value)
            if j in PERCENT:
                cell.value = value / 100
                cell.number_format = "0.0%"
            elif isinstance(value, datetime):
                cell.number_format = "yyyy-mm-dd hh:mm"
            elif isinstance(value, str):
                cell.data_type = "s"
    sheet.auto_filter.ref = sheet.dimensions
    stream = BytesIO()
    book.save(stream)
    return stream.getvalue()


def download(db, w, role, file_type, ranking):
    records = rows(db, w, role, ranking)
    if file_type == "xlsx":
        body, media = spreadsheet(records), XLSX
    else:
        stream = StringIO(newline="")
        writer = csv.writer(stream)
        writer.writerow(HEADERS)
        for record in records:
            writer.writerow(csv_cell(i, v) for i, v in enumerate(record))
        body, media = stream.getvalue().encode("utf-8-sig"), "text/csv"
    return Response(
        body,
        media_type=media,
        headers={
            "Content-Disposition": f'attachment; filename="tmi-search-{ranking}.{file_type}"',
            "Cache-Control": "no-store",
        },
    )
