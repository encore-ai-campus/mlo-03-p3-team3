"""검색 용량 추정: 실측값(2026-12-21~22) + 페르소나 성장 시나리오 → 시점별 처리량 상한과 예상 지연.

실측(운영 경로, 게시물 약 2.1만 건):
- 처리량 상한 3.2건/초, 이때 MariaDB(1 vCPU) CPU 100%, FastAPI CPU 13%
  → 검색 1건이 DB CPU를 약 0.31초, 앱 CPU를 약 0.04초 쓴다
- 단건 p50 374ms(비로그인) → DB 0.31초 + 앱·네트워크 약 0.06초

모델(단순화, 추정용):
- DB CPU 시간 = 고정분(차단 목록·요약·검색 기록 쓰기) + 스캔분(게시물 수에 비례, LIKE '%q%' 전체 스캔 4회)
  스캔분 비율 SCAN_SHARE=0.6은 로컬 실습 측정(같은 LIKE가 240만 행에서 5.4초, 약 2.2ms/천 행)으로 맞췄다.
  버퍼 풀을 넘는 순간의 디스크 I/O는 넣지 않았으므로 큰 규모에서는 실제가 더 나쁘다.
- 처리량 상한 = DB 코어 수 / DB CPU 시간
- 피크 응답 시간은 열린 대기열(M/M/c) 근사. p95 ≈ 1.5 × 서비스 시간 + 1.5 × 평균 대기
  (측정 시점 0.85건/초 지속 부하 실측 p95 530ms에 대해 이 식은 약 700ms로, 약간 비관적이다)

  python capacity.py
  python capacity.py --db-cores 4 --count-removed
"""

import argparse
import math

N0 = 21_000  # 측정 시점 게시물 수(약)
DB_CPU0 = 1 / 3.2  # 측정 시점 검색 1건의 DB CPU 초
APP_CPU = 0.13 / 3.2  # 검색 1건의 앱 CPU 초
NET = 0.06  # 앱·네트워크 고정 지연(초)
SCAN_SHARE = 0.6  # 측정 시점 DB CPU 중 스캔분 비율
COUNT_FACTOR = 0.25  # COUNT 3회 제거 시 스캔분 비율(스캔 4회 → 1회)
ES_LATENCY = 0.03  # ES 조회(로컬 실측 1.4~5.8ms + 여유)

# 페르소나 시뮬레이션 시나리오(README 표): (이름, 누적 게시물, 피크 검색/초 범위 상단)
SCENARIOS = [
    ("측정 시점", N0, 0.85),
    ("현재(가정)", 820_000, 0.7),
    ("1년 후", 3_600_000, 1.4),
    ("2년 후", 9_200_000, 2.8),
]


def erlang_c(c: int, a: float) -> float:
    """M/M/c에서 대기할 확률. a = 도착률 × 서비스 시간(제공 부하)."""
    if a >= c:
        return 1.0
    s = sum(a**k / math.factorial(k) for k in range(c))
    top = a**c / math.factorial(c) * c / (c - a)
    return top / (s + top)


def estimate(posts: int, peak: float, cores: int, count_removed: bool, es: bool) -> dict:
    if es:
        svc, cap = ES_LATENCY, 1 / APP_CPU  # DB 스캔 없음, 앱 1코어가 상한
    else:
        scan = DB_CPU0 * SCAN_SHARE * posts / N0 * (COUNT_FACTOR if count_removed else 1)
        svc = DB_CPU0 * (1 - SCAN_SHARE) + scan
        cap = cores / svc
    single = svc + NET + (APP_CPU if es else 0)
    if peak >= cap:
        return {"cap": cap, "single": single, "p95": math.inf}
    c = 1 if es else cores
    wait = erlang_c(c, peak * svc) * svc / (c - peak * svc)
    return {
        "cap": cap,
        "single": single,
        "p95": 1.5 * svc + 1.5 * wait + NET + (APP_CPU if es else 0),
    }


def fmt_s(x: float) -> str:
    if math.isinf(x):
        return "포화"
    return f"{x * 1000:.0f}ms" if x < 1 else f"{x:.1f}s"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db-cores", type=int, default=1)
    ap.add_argument("--count-removed", action="store_true")
    ap.add_argument("--es", action="store_true", help="Elasticsearch 도입 가정")
    ap.add_argument("--target-p95", type=float, default=1.0)
    a = ap.parse_args()
    label = (
        "ES" if a.es else f"LIKE, DB {a.db_cores}코어" + (", COUNT 제거" if a.count_removed else "")
    )
    print(f"[{label}] 목표: 피크에서 p95 {a.target_p95:.1f}s 이하\n")
    print(
        f"{'시점':10s} {'게시물':>10s} {'피크':>6s} {'상한':>9s} {'단건':>8s} {'피크 p95':>9s}  판정"
    )
    for name, posts, peak in SCENARIOS:
        r = estimate(posts, peak, a.db_cores, a.count_removed, a.es)
        ok = "충족" if r["p95"] <= a.target_p95 else "미달"
        print(
            f"{name:10s} {posts:>10,d} {peak:>5.2f}/s {r['cap']:>7.2f}/s {fmt_s(r['single']):>8s} {fmt_s(r['p95']):>9s}  {ok}"
        )


if __name__ == "__main__":
    main()
