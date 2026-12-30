"""검색어·식별자 없이 공개 순위의 숫자와 고정 레이블만 내보낸다."""

import csv
from datetime import datetime, timedelta
from io import BytesIO, StringIO

from fastapi import Response

from tmi_admin.modules.analytics import keywords, quality_alert, search_freshness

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
    "검색량 집계",
    "기간 품질 집계",
    "검색량 비교",
    "품질 비교",
    "품질 검사",
    "경고 대상",
    "비교 시작(KST)",
    "비교 종료 미포함(KST)",
    "순위 집계",
    "비교 기간 순위 집계",
    "순위 비교",
    "시간당 최대 고유 인원",
    "기존 검색 수",
]
CHECKS = {
    "unchecked": "검사 기록 없음",
    "partial": "일부 검사 미실행",
    "error": "검사 상태 확인 실패",
    "fail": "품질 경고",
    "pass": "검사 통과",
}
METRICS = {"volume": "검색량", "quality": "검색 품질", "comparison": "기간 비교"}
STATUS = {
    "legacy": "기존 검색량",
    "uninitialized": "가동 전 · 기존 검색량",
    "delayed": "지연",
    "demo": "시연 자료",
    "partial": "일부 집계",
    "final": "확정",
    "provisional": "잠정",
    "missing": "미집계",
    "error": "조회 오류",
}
COMPARISONS = {
    "missing": "비교 불가",
    "protected": "소수 보호",
    "insufficient": "기준 부족",
    "new": "신규",
    "available": "증가율 제공",
}
RANKING = {"popular": "인기", "rising": "급상승", "new": "신규"}
PERCENT = {5, 6, 7, 16}
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def rows(db, w, role, ranking):
    report = keywords.report(db, w, role)
    items = report["items"]
    current = report.get("ranking_state", "legacy")
    previous = report.get("comparison_period_state", current)
    if ranking == "rising":
        items = sorted((r for r in items if r["rising"]), key=lambda r: -r["volume"] / r["before"])
    elif ranking == "new":
        items = [r for r in items if r["before"] == 0]
    end = w.end.replace(minute=0, second=0, microsecond=0) + timedelta(hours=9)
    start = end - (w.end - w.start)
    if not items:
        return
    jobs = search_freshness.report(db, w)["jobs"]
    checks = quality_alert.summary(db, w)
    warnings = (checks["quality_warning"] or {}).get("affected", [])
    affected = sorted(
        {f"{warning['day']} {METRICS[m]}" for warning in warnings for m in warning["metrics"]}
    )
    previous_end = w.previous_end.replace(minute=0, second=0, microsecond=0) + timedelta(hours=9)
    for rank, r in enumerate(items, 1):
        state = r.get("quality_state", "missing")
        measured = state in ("final", "partial", "provisional")
        volume_ok = (
            jobs["volume"]["comparable"]
            and r["comparison_state"] in ("available", "new")
            and current == previous
            and current in ("legacy", "final")
        )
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
            STATUS[jobs["volume"]["state"]],
            STATUS[jobs["quality"]["state"]],
            "비교 가능" if volume_ok else "확정 비교 보류",
            "비교 가능" if jobs["quality"]["comparable"] and state == "final" else "확정 비교 보류",
            CHECKS[checks["quality_checks"]],
            ", ".join(affected) or None,
            previous_end - (w.previous_end - w.previous_start),
            previous_end,
            STATUS[current],
            STATUS[previous],
            COMPARISONS[r["comparison_state"]],
            r.get("hourly_peak"),
            r.get("raw_volume", r["volume"]),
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
        sheet.column_dimensions[cell.column_letter].width = (
            23 if cell.column in (10, 11, 24, 25) else 36 if cell.column == 23 else 18
        )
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
