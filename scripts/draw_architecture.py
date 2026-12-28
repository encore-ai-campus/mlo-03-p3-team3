"""서비스 구조 그림을 만든다. 서버 구성이 바뀌면 아래 상자와 선을 고치고 다시 실행한다.

실행: python scripts/draw_architecture.py [Chrome 경로]
"""

import pathlib
import subprocess
import sys
import tempfile

OUT = pathlib.Path(__file__).resolve().parents[1] / "docs" / "system-architecture.png"
CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
W, H = 1240, 880
INK, SUB = "#1f2430", "#5b6472"
WEB, APP, DATA, EVENT, GRAY = "#2f6fb5", "#23806a", "#6d55a8", "#c0622a", "#8a93a0"
FILL = {WEB: "#eef5fc", APP: "#edf7f3", DATA: "#f4f0fb", EVENT: "#fdf3ea", GRAY: "#f5f6f8"}


def text(x, y, value, size=13, color=SUB, weight=400, anchor="middle"):
    return (
        f'<text x="{x}" y="{y}" font-size="{size}" fill="{color}" '
        f'font-weight="{weight}" text-anchor="{anchor}">{value}</text>'
    )


def box(x, y, w, h, title, lines, color, off=False):
    dash = ' stroke-dasharray="6 5"' if off else ""
    body = (
        f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="10" '
        f'fill="{FILL[color]}" stroke="{color}" stroke-width="1.6"{dash}/>'
    )
    top = y + (h - 20 * len(lines)) / 2 + 5
    body += text(x + w / 2, top, title, 16, INK, 700)
    return body + "".join(text(x + w / 2, top + 21 + 19 * i, v) for i, v in enumerate(lines))


def line(points, color, label="", at=None, off=False, anchor="middle"):
    path = " ".join(f"{'M' if i == 0 else 'L'}{x},{y}" for i, (x, y) in enumerate(points))
    dash = ' stroke-dasharray="6 5"' if off else ""
    out = (
        f'<path d="{path}" fill="none" stroke="{color}" stroke-width="1.8"{dash} '
        f'marker-end="url(#m{color[1:]})"/>'
    )
    return out + (text(*at, label, 13, color, 600, anchor) if label else "")


def picture():
    out = text(40, 46, "TMI 서비스 구조", 24, INK, 700, "start")
    out += text(1200, 46, "2026-12-28 · 실제 서버 응답 확인", 13, SUB, 400, "end")

    out += box(40, 90, 170, 76, "브라우저", ["SNS · 관리자 · 광고주"], WEB)
    out += box(300, 90, 170, 76, "HAProxy", ["주소와 경로로 나눔"], WEB)
    out += box(600, 90, 270, 76, "Nginx 2대 · Vue", ["세 서비스의 화면과 사진"], WEB)
    out += box(970, 90, 230, 76, "GitHub → Jenkins", ["대기 서버에 배포한 뒤 전환"], GRAY)
    out += line([(210, 128), (298, 128)], WEB)
    out += line([(470, 128), (598, 128)], WEB, "화면 · 사진", (534, 119))
    out += line([(970, 128), (872, 128)], GRAY, "배포", (921, 119))

    out += (
        f'<rect x="300" y="226" width="570" height="112" rx="10" '
        f'fill="{FILL[APP]}" stroke="{APP}" stroke-width="1.6"/>'
    )
    out += text(585, 250, "FastAPI 2대 · Blue/Green", 16, INK, 700)
    services = [
        ("SNS", "글 · 댓글 · 채팅"),
        ("관리자", "통계 · 신고 · 조치"),
        ("광고주", "광고 등록 · 성과"),
    ]
    for i, (name, what) in enumerate(services):
        x = 316 + 182 * i
        out += f'<rect x="{x}" y="264" width="174" height="60" rx="8" fill="#fff" stroke="{APP}"/>'
        out += text(x + 87, 290, name, 14, INK, 700) + text(x + 87, 310, what)
    out += line([(385, 166), (385, 224)], WEB, "API", (396, 200), anchor="start")
    out += line([(1085, 166), (1085, 282), (872, 282)], GRAY, "배포", (980, 273))

    out += box(
        300, 420, 240, 96, "MariaDB · 원본", ["tmi · tmi_ads · tmi_admin", "서비스별 DB 3개"], DATA
    )
    out += box(640, 420, 200, 96, "Elasticsearch", ["글 검색"], DATA)
    out += box(
        950, 420, 220, 96, "MongoDB", ["댓글 · 채팅 · 행동 저장", "화면은 아직 읽지 않음"], DATA
    )
    out += line([(420, 338), (420, 418)], APP, "읽기 · 쓰기", (431, 384), anchor="start")
    out += line([(740, 338), (740, 418)], APP, "검색", (751, 384), anchor="start")

    out += box(300, 594, 160, 80, "발행기", ["Outbox를 읽어 보냄"], EVENT)
    out += box(520, 594, 160, 80, "Kafka", ["브로커 1대"], EVENT)
    out += box(760, 594, 130, 42, "Logstash", [], EVENT)
    out += box(970, 594, 180, 80, "Python 컨슈머", ["종류별로 저장"], EVENT)
    out += line([(380, 516), (380, 592)], EVENT, "바뀐 내용", (391, 560), anchor="start")
    out += line([(460, 634), (518, 634)], EVENT)
    out += line([(680, 615), (758, 615)], EVENT)
    out += line([(680, 656), (968, 656)], EVENT)
    out += line([(800, 594), (800, 518)], EVENT, "새 글 반영", (811, 560), anchor="start")
    out += line([(1060, 594), (1060, 518)], EVENT, "저장", (1071, 560), anchor="start")
    out += line(
        [(300, 294), (210, 294), (210, 706), (560, 706), (560, 676)],
        EVENT,
        "행동 기록",
        (201, 380),
        anchor="end",
    )

    out += box(500, 750, 200, 84, "Spark", ["집계 · 도배 탐지"], EVENT, off=True)
    out += box(
        800, 750, 220, 84, "HDFS · YARN", ["마스터 3대 · 워커 3대", "클러스터는 켜져 있음"], DATA
    )
    out += line([(630, 674), (630, 748)], EVENT, off=True)
    out += line([(700, 792), (798, 792)], EVENT, "원본 저장", (749, 783), off=True)
    out += line(
        [(500, 792), (252, 792), (252, 468), (298, 468)], EVENT, "집계 결과", (376, 783), off=True
    )

    out += box(40, 750, 170, 84, "관제", ["Grafana · Prometheus", "Loki · Alloy"], GRAY)
    out += box(1050, 750, 150, 84, "MinIO", ["설치됨 · 연결 전"], GRAY, off=True)
    out += line([(40, 862), (84, 862)], INK) + text(94, 867, "운영 중", anchor="start")
    out += line([(170, 862), (214, 862)], INK, off=True) + text(
        224, 867, "준비됨 · 켜기 전", anchor="start"
    )
    return out


def main():
    marks = "".join(
        f'<marker id="m{c[1:]}" viewBox="0 0 10 10" refX="8" refY="5" '
        f'markerWidth="7" markerHeight="7"'
        f' orient="auto"><path d="M0,0 L10,5 L0,10 z" fill="{c}"/></marker>'
        for c in (INK, WEB, APP, DATA, EVENT, GRAY)
    )
    page = (
        '<!doctype html><meta charset="utf-8"><style>body{margin:0;background:#fff}'
        'svg{display:block;font-family:"Malgun Gothic","Noto Sans KR",sans-serif}</style>'
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}">'
        f"<defs>{marks}</defs>{picture()}</svg>"
    )
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        source = pathlib.Path(tmp) / "page.html"
        source.write_text(page, encoding="utf-8")
        subprocess.run(
            [
                sys.argv[1] if len(sys.argv) > 1 else CHROME,
                "--headless=new",
                "--disable-gpu",
                "--hide-scrollbars",
                "--force-device-scale-factor=2",
                f"--user-data-dir={tmp}/profile",
                f"--window-size={W},{H}",
                f"--screenshot={OUT}",
                source.as_uri(),
            ],
            check=True,
            capture_output=True,
            timeout=60,
        )


if __name__ == "__main__":
    main()
