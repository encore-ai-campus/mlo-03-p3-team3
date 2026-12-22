"""run_stages.py 결과 여러 개를 같은 단계끼리 나란히 비교한다. 첫 폴더가 기준이다.

  python compare.py 기준폴더 비교폴더 [...]

- 응답시간은 단계의 모든 성공 요청, 처리량과 CPU는 앞 30초를 뺀 구간으로 구한다(analyze.py와 같음).
- 'p95 변화'의 범위는 부트스트랩 95% 신뢰구간이다. 0%를 걸치면 차이가 있다고 말하기 어렵다.
  요청끼리 독립이라고 보므로 실제 불확실성은 이보다 크다. 회차별 값도 함께 본다.
- '글 검색'은 검색 엔진을 바꾸면 달라지는 요청(scope가 all·posts)만 모은 것이다.
"""

import argparse
import csv
import json
import random
import statistics as st
from collections import defaultdict
from pathlib import Path

from analyze import cpu_samples, q, sec_of_day


def load(folder: Path) -> dict:
    meta_file = folder / "meta.json"
    meta = json.loads(meta_file.read_text(encoding="utf-8")) if meta_file.exists() else {}
    cpu = defaultdict(list)
    for path in sorted(folder.glob("mon-*.txt")):
        # 배포로 서버가 바뀐 측정은 mon-app204.txt처럼 이름이 더 있다. 앞부분으로 묶는다.
        kind = next((k for k in ("app", "db", "es") if path.stem[4:].startswith(k)), None)
        if kind:
            cpu[kind].append(cpu_samples(str(path)))
    rows = defaultdict(list)
    for path in sorted(folder.glob("*/requests.csv")):
        with open(path, encoding="utf-8") as file:
            for row in csv.DictReader(file):
                if row["step_users"] not in ("0", ""):
                    rows[path.parent.name, int(row["step_users"])].append(row)
    return {"name": meta.get("label", folder.name), "meta": meta, "cpu": cpu, "rows": rows}


def times(rows: list[dict]) -> list[float]:
    return [float(row["ms"]) for row in rows if row["status"] == "200"]


def summary(run: dict, key: tuple[str, int]) -> dict:
    rows = run["rows"][key]
    good = [row for row in rows if row["status"] == "200"]
    rps, spans, by_round = [], [], []
    for number in sorted({row["round"] for row in good}):
        part = [row for row in good if row["round"] == number]
        stamps = sorted(float(row["ts"]) for row in part)
        by_round.append(q(times(part), 0.95))
        if len(stamps) >= 10 and stamps[-1] - stamps[0] > 35:
            start, end = stamps[0] + 30, stamps[-1]
            rps.append(sum(t >= start for t in stamps) / (end - start))
            spans.append((sec_of_day(start), sec_of_day(end)))
    cpu = {}
    for kind, servers in run["cpu"].items():
        means = []
        for samples in servers:
            values = [v for t, v in samples if any(lo <= t <= hi for lo, hi in spans)]
            if values:
                means.append(st.mean(values))
        if means:
            cpu[kind] = max(means)  # 요청을 받은 서버가 더 높다
    ms = times(rows)
    return {
        "n": len(rows),
        "bad": len(rows) - len(good),
        "rps": st.mean(rps) if rps else 0.0,
        "p50": q(ms, 0.5) if ms else 0.0,
        "p95": q(ms, 0.95) if ms else 0.0,
        "rounds": by_round,
        "cpu": cpu,
    }


def change(base: list[float], new: list[float], repeat: int = 400) -> str:
    """기준 대비 p95 변화율과 95% 신뢰구간."""
    if len(base) < 20 or len(new) < 20:
        return "-"
    rng = random.Random(1)

    def p95(values: list[float]) -> float:
        return q(rng.choices(values, k=len(values)), 0.95)

    ratios = sorted(p95(new) / p95(base) - 1 for _ in range(repeat))
    low, high = ratios[int(repeat * 0.025)], ratios[int(repeat * 0.975)]
    return f"{q(new, 0.95) / q(base, 0.95) - 1:+.0%} ({low:+.0%}~{high:+.0%})"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("runs", nargs="+", type=Path)
    runs = [load(path) for path in ap.parse_args().runs]
    base = runs[0]
    print("## 측정 조건\n")
    for run in runs:
        meta = run["meta"]
        print(
            f"- {run['name']}: {meta.get('note') or '조건 기록 없음'}, {meta.get('started', '-')}"
        )
    hashes = {run["meta"].get("queries_sha256") for run in runs}
    if len(hashes) > 1:
        print("- **검색어 파일이 같은지 확인되지 않았습니다.** 기록이 없거나 값이 다릅니다.")

    print("\n## 단계별 결과\n")
    print(
        "| 단계 | 사용자 | 측정 | 요청 | 실패 | 초당 | p50 | p95 | 회차별 p95 | p95 변화 | 백엔드 | DB | ES |"
    )
    print("|---|---:|---|---:|---:|---:|---:|---:|---|---|---:|---:|---:|")
    for key in sorted({key for run in runs for key in run["rows"]}):
        for run in runs:
            if key not in run["rows"]:
                continue
            s = summary(run, key)
            diff = (
                "기준" if run is base else change(times(base["rows"][key]), times(run["rows"][key]))
            )
            cpu = [f"{s['cpu'][k]:.0f}%" if k in s["cpu"] else "-" for k in ("app", "db", "es")]
            rounds = " / ".join(f"{value:,.0f}" for value in s["rounds"])
            cells = [key[0], key[1], run["name"], f"{s['n']:,}", s["bad"], f"{s['rps']:.1f}"]
            # 모두 실패한 단계는 응답시간이 없다. 0ms로 보이지 않게 한다.
            p50, p95 = (f"{s[k]:,.0f}" if s["n"] > s["bad"] else "-" for k in ("p50", "p95"))
            cells += [p50, p95, rounds or "-", diff, *cpu]
            print("|", " | ".join(map(str, cells)), "|")

    print("\n## 요약\n")
    print("| 측정 | 최대 처리량(초당) | p95 1초 이하인 최대 초당 요청 | 실패 |")
    print("|---|---:|---:|---:|")
    for run in runs:
        found = [summary(run, key) for key in run["rows"] if key[0][0] in "123"]
        fast = [s["rps"] for s in found if s["n"] > s["bad"] and s["p95"] <= 1000]
        bad = sum(summary(run, key)["bad"] for key in run["rows"])
        top, comfortable = max((s["rps"] for s in found), default=0), max(fast, default=0)
        print(f"| {run['name']} | {top:.1f} | {comfortable:.1f} | {bad} |")

    # 측정마다 도달한 단계가 다르므로 모두에게 있는 단계만 합친다.
    shared = [k for k in base["rows"] if k[0][0] in "12" and all(k in run["rows"] for run in runs)]
    print("\n## 검색어 분류별 (1~2단계 공통 구간, p50 / p95 ms)\n")
    print("| 분류 |", " | ".join(run["name"] for run in runs), "|")
    print("|---|" + "---:|" * len(runs))
    groups = [("글 검색 전체", None)] + [
        (c, c) for c in ("common", "mid", "rare", "tag", "user", "none")
    ]
    for title, category in groups:
        cells = []
        for run in runs:
            ms = times(
                [
                    row
                    for key in shared
                    for row in run["rows"][key]
                    if row["scope"] in ("all", "posts") and category in (None, row["category"])
                ]
            )
            cells.append(f"{q(ms, 0.5):,.0f} / {q(ms, 0.95):,.0f}" if ms else "-")
        print(f"| {title} |", " | ".join(cells), "|")


if __name__ == "__main__":
    main()
