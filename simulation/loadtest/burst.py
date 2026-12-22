"""로그인 없이 하는 계단식 동시성 테스트.

동시 요청 수 c를 LT_STEPS(기본 1→2→4→8→16→32→48)로 올리며, c건을 동시에 보내고 모두 끝날 때까지
기다리는 '버스트'를 반복한다. 버스트 처리량 = c / 벽시계 시간.

비로그인 검색 제한(키: 클라이언트 IP, 1분 60회)을 넘지 않도록 최근 61초 요청 수를 BUDGET 이하로 유지한다.
운영 경로에서는 HAProxy 뒤라 비로그인 사용자 전체가 이 한도를 나눠 쓴다(이슈 #143). 테스트 중
실제 사용자의 비로그인 검색이 429를 받을 수 있으니 사용량이 적은 시간에 돌린다.

  python burst.py --host https://192.168.0.201 --out burst-out
  python analyze.py burst-out
"""

import argparse
import csv
import json
import random
import ssl
import time
import urllib.parse
import urllib.request
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from queries import CATEGORY_WEIGHTS, SCOPE_WEIGHTS, load_queries

HERE = Path(__file__).resolve().parent
CTX = ssl._create_unverified_context()  # 사설 인증서
QUERIES = load_queries()
BUDGET = 54  # 61초 창당 최대 요청 수(한도 60에 여유)


def pick(weights: dict) -> str:
    return random.choices(list(weights), weights=list(weights.values()))[0]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="https://192.168.0.201")
    ap.add_argument("--out", default=time.strftime("burst-%Y%m%d-%H%M"))
    ap.add_argument("--steps", default="1,2,4,8,16,32,48")
    ap.add_argument("--step-sec", type=int, default=420)
    ap.add_argument("--rounds", type=int, default=3)
    a = ap.parse_args()
    steps = [int(x) for x in a.steps.split(",")]
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    sent: deque[float] = deque()

    def one(_):
        cat, scope = pick(CATEGORY_WEIGHTS), pick(SCOPE_WEIGHTS)
        q = random.choice(QUERIES[cat])
        url = a.host + "/api/search?" + urllib.parse.urlencode({"q": q, "scope": scope})
        t0 = time.perf_counter()
        counts = {}
        try:
            r = urllib.request.urlopen(url, timeout=60, context=CTX)
            counts = json.loads(r.read()).get("counts") or {}
            status = r.status
        except Exception as e:  # noqa: BLE001 - HTTP 오류 코드도 기록만 한다
            status = getattr(e, "code", 0)
        return cat, scope, (time.perf_counter() - t0) * 1000, status, counts

    def wait_budget(c: int) -> None:
        while True:
            now = time.time()
            while sent and sent[0] < now - 61:
                sent.popleft()
            if len(sent) + c <= BUDGET:
                return
            time.sleep(max(0.2, sent[0] + 61.2 - now))

    fr = open(out / "requests.csv", "w", newline="", encoding="utf-8")
    wr = csv.writer(fr)
    wr.writerow(
        [
            "ts",
            "round",
            "conc",
            "burst",
            "category",
            "scope",
            "ms",
            "status",
            "posts",
            "users",
            "tags",
        ]
    )
    fb = open(out / "bursts.csv", "w", newline="", encoding="utf-8")
    wb = csv.writer(fb)
    wb.writerow(["ts", "round", "conc", "burst", "wall_ms", "ok", "fail", "rps"])
    burst_id = 0
    with ThreadPoolExecutor(max_workers=max(steps)) as pool:
        for rnd in range(1, a.rounds + 1):
            for c in steps:
                end, nb = time.time() + a.step_sec, 0
                while time.time() < end:
                    wait_budget(c)
                    now = time.time()
                    sent.extend([now] * c)
                    burst_id, nb = burst_id + 1, nb + 1
                    t0 = time.perf_counter()
                    res = list(pool.map(one, range(c)))
                    wall = (time.perf_counter() - t0) * 1000
                    ok = sum(1 for r in res if r[3] == 200)
                    for cat, scope, ms, status, cn in res:
                        wr.writerow(
                            [
                                f"{now:.3f}",
                                rnd,
                                c,
                                burst_id,
                                cat,
                                scope,
                                f"{ms:.1f}",
                                status,
                                cn.get("posts"),
                                cn.get("users"),
                                cn.get("tags"),
                            ]
                        )
                    wb.writerow(
                        [
                            f"{now:.3f}",
                            rnd,
                            c,
                            burst_id,
                            f"{wall:.1f}",
                            ok,
                            c - ok,
                            f"{c / wall * 1000:.2f}",
                        ]
                    )
                    fr.flush()
                    fb.flush()
                print(
                    time.strftime("%H:%M:%S"), f"round {rnd} conc {c} done, bursts {nb}", flush=True
                )
    print("done ->", out)


if __name__ == "__main__":
    main()
