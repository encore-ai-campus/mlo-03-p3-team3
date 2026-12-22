"""부하 테스트 결과 집계: 단계별 p50/p95/p99와 부트스트랩 95% 신뢰구간, 처리량, (있으면) 서버 CPU.

  python analyze.py burst-out                 # burst.py 결과 (conc 기준)
  python analyze.py out --cpu-app mon-204.txt --cpu-db mon-206.txt   # locustfile ladder 결과

서버 CPU 파일은 측정 중 각 서버에서 아래처럼 남긴 것이다(서버 시계는 UTC 기준으로 맞춰 읽는다).
  top -b -d 5 -n 700 -w 200 | grep --line-buffered -E '^top -|^%Cpu|uvicorn|mariadbd' > mon.txt
"""

import argparse
import csv
import random
import re
import statistics as st
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

random.seed(1)


def q(a: list[float], p: float) -> float:
    a = sorted(a)
    k = (len(a) - 1) * p
    f = int(k)
    c = min(f + 1, len(a) - 1)
    return a[f] + (a[c] - a[f]) * (k - f)


def ci(a: list[float], p: float, n: int = 1000) -> tuple[float, float]:
    b = sorted(q(random.choices(a, k=len(a)), p) for _ in range(n))
    return b[int(0.025 * n)], b[int(0.975 * n)]


def cpu_samples(path: str | None) -> list[tuple[int, float]]:
    """top 출력에서 (UTC 하루 중 초, CPU 사용률%)."""
    if not path:
        return []
    out, t = [], None
    for line in open(path, encoding="utf-8", errors="ignore"):
        m = re.match(r"top - (\d\d):(\d\d):(\d\d)", line)
        if m:
            t = int(m[1]) * 3600 + int(m[2]) * 60 + int(m[3])
            continue
        m = re.match(r"%Cpu\(s\):.*?([\d.]+) id", line)
        if m and t is not None:
            out.append((t, 100 - float(m[1])))
    return out


def sec_of_day(ts: float) -> int:
    d = datetime.fromtimestamp(ts, UTC)
    return d.hour * 3600 + d.minute * 60 + d.second


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("dir")
    ap.add_argument("--cpu-app")
    ap.add_argument("--cpu-db")
    a = ap.parse_args()
    rows = list(csv.DictReader(open(Path(a.dir) / "requests.csv", encoding="utf-8")))
    key = "conc" if "conc" in rows[0] else "step_users"
    rows = [r for r in rows if r[key] not in ("0", "")]
    app, db = cpu_samples(a.cpu_app), cpu_samples(a.cpu_db)
    # burst.py 결과는 한도 대기 시간이 끼어 있으므로 처리량을 버스트별 값(c / 완료 시간)으로 본다
    bursts_csv = Path(a.dir) / "bursts.csv"
    bursts = list(csv.DictReader(open(bursts_csv, encoding="utf-8"))) if bursts_csv.exists() else []
    print("status", dict(Counter(r["status"] for r in rows)))
    print(
        f"{key:>5} {'n':>5} {'p50 [95% CI]':>20} {'p95 [95% CI]':>22} {'p99':>6} {'rps':>5} {'app':>4} {'db':>4}"
    )
    for step in sorted({int(r[key]) for r in rows}):
        ok = [r for r in rows if int(r[key]) == step and r["status"] == "200"]
        ms = [float(r["ms"]) for r in ok]
        thr, ca, cd = [], [], []
        for rnd in sorted({r["round"] for r in ok}):
            ts = sorted(float(r["ts"]) for r in ok if r["round"] == rnd)
            if len(ts) < 10:
                continue
            s, e = ts[0] + 30, ts[-1]  # 단계 시작 30초는 램프업으로 보고 뺀다
            thr.append(sum(1 for t in ts if t >= s) / (e - s))
            lo, hi = sec_of_day(s), sec_of_day(e)
            ca += [v for t, v in app if lo <= t <= hi]
            cd += [v for t, v in db if lo <= t <= hi]
        if bursts:
            thr = [float(b["rps"]) for b in bursts if int(b["conc"]) == step]
        c50, c95 = ci(ms, 0.5), ci(ms, 0.95)
        pct = lambda x: f"{st.mean(x):3.0f}%" if x else "   -"  # noqa: E731
        print(
            f"{step:5d} {len(ms):5d} {q(ms, 0.5):7.0f} [{c50[0]:.0f}-{c50[1]:.0f}] "
            f"{q(ms, 0.95):7.0f} [{c95[0]:.0f}-{c95[1]:.0f}] {q(ms, 0.99):6.0f} "
            f"{st.mean(thr) if thr else 0:5.2f} {pct(ca)} {pct(cd)}"
        )
    print("\n분류별 p50/p95 (전체 단계)")
    for cat in sorted({r["category"] for r in rows}):
        ms = [float(r["ms"]) for r in rows if r["category"] == cat and r["status"] == "200"]
        if ms:
            print(f"  {cat:8s} n={len(ms):5d} {q(ms, 0.5):6.0f} / {q(ms, 0.95):6.0f}")


if __name__ == "__main__":
    main()
