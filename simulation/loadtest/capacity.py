"""검색 용량 추정: 개선 후 실측값(2026-12-22, v0.7.0) → 게시물 수별 처리량 상한과 예상 지연.

실측(운영 경로, 로그인 사용자, 게시물 35,768건, MariaDB 2 vCPU):
- 처리량 상한 9.7건/초, 이때 MariaDB CPU 100% → 검색 1건이 DB CPU를 약 0.21초 쓴다

게시물 증가(임시 MariaDB 11.8, CPU 1개, 버퍼 풀 2GB, 같은 검색 90건):
  3.6만 59ms · 7.2만 96ms · 14.4만 179ms · 28.8만 355ms (검색 1건의 DB CPU)
  → 고정분 17ms + 1천 건당 1.18ms. 3.6만 건에서 게시물 수에 비례하는 몫은 71%

모델(단순화, 추정용):
- DB CPU 시간 = 운영 실측 0.21초 × (고정 29% + 71% × 게시물 수 / 35,768)
- 처리량 상한 = DB 코어 수 / DB CPU 시간
- p95 = 1.6 × DB CPU 시간 + 2.3 × 평균 대기(M/M/c) + 0.03초. 계수는 실측 1~8건/초에 맞췄다(--check)
- 운영은 물리 코어 2개인 PC에서 VM 여러 대가 함께 돌아 코어를 늘려도 이만큼 빨라지지 않을 수 있다
- 표가 버퍼 풀(2GB)을 넘으면 디스크 I/O가 더해져 실제가 더 나쁘다

  python capacity.py                 # 시나리오별 추정과 목표를 지킬 수 있는 게시물 수
  python capacity.py --db-cores 4
  python capacity.py --check         # 모델과 실측 비교
"""

import argparse
import math

N0 = 35_768  # 측정 시점 게시물 수
DB_CORES0 = 2
DB_CPU0 = DB_CORES0 / 9.7  # 검색 1건의 DB CPU 초
SCAN_SHARE = 0.71  # DB CPU 중 게시물 수에 비례하는 몫
P95_SERVICE, P95_WAIT, NET = 1.6, 2.3, 0.03
TARGET_RPS = 9.0  # SR-P3

# 실측 (건/초, p95 초)
MEASURED = [(1.0, 0.367), (2.0, 0.388), (3.0, 0.427), (4.0, 0.410), (6.0, 0.703), (8.0, 1.328)]

# 페르소나 시뮬레이션 시나리오(README 표): (이름, 누적 게시물, 피크 검색/초 범위 상단)
SCENARIOS = [
    ("측정 시점", N0, 0.7),
    ("2배", N0 * 2, 0.7),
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


def db_cpu(posts: int) -> float:
    return DB_CPU0 * (1 - SCAN_SHARE + SCAN_SHARE * posts / N0)


def p95(posts: int, rps: float, cores: int) -> float:
    svc = db_cpu(posts)
    if rps * svc >= cores:
        return math.inf
    wait = erlang_c(cores, rps * svc) * svc / (cores - rps * svc)
    return P95_SERVICE * svc + P95_WAIT * wait + NET


def max_posts(ok) -> int:
    """조건 ok(게시물 수)를 지키는 가장 큰 게시물 수(1천 건 단위). 지키지 못하면 0."""
    low, high = 0, 100_000
    while low < high:
        mid = (low + high + 1) // 2
        low, high = (mid, high) if ok(mid * 1000) else (low, mid - 1)
    return low * 1000


def fmt_s(x: float) -> str:
    if math.isinf(x):
        return "포화"
    return f"{x * 1000:.0f}ms" if x < 1 else f"{x:.1f}s"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db-cores", type=int, default=DB_CORES0)
    ap.add_argument("--target-p95", type=float, default=1.0)
    ap.add_argument("--check", action="store_true", help="모델과 실측 비교")
    a = ap.parse_args()
    if a.check:
        print(f"{'건/초':>5s} {'실측 p95':>9s} {'모델 p95':>9s} {'차이':>6s}")
        for rps, real in MEASURED:
            model = p95(N0, rps, DB_CORES0)
            print(f"{rps:>5.1f} {fmt_s(real):>9s} {fmt_s(model):>9s} {model / real - 1:>+6.0%}")
        return
    print(f"[LIKE, DB {a.db_cores}코어] 목표: 피크에서 p95 {a.target_p95:.1f}s 이하\n")
    print(f"{'시점':10s} {'게시물':>10s} {'피크':>7s} {'상한':>9s} {'피크 p95':>9s}  판정")
    for name, posts, peak in SCENARIOS:
        value = p95(posts, peak, a.db_cores)
        ok = "충족" if value <= a.target_p95 else "미달"
        cap = a.db_cores / db_cpu(posts)
        print(f"{name:10s} {posts:>10,d} {peak:>5.2f}/s {cap:>7.2f}/s {fmt_s(value):>9s}  {ok}")
    print("\n목표를 지킬 수 있는 최대 게시물 수")
    n = max_posts(lambda posts: a.db_cores / db_cpu(posts) >= TARGET_RPS)
    print(f"  처리량 {TARGET_RPS:.0f}건/초 이상: 약 {n:,d}건")
    for rps in (0.7, 1.4, 3.0):
        n = max_posts(lambda posts, rps=rps: p95(posts, rps, a.db_cores) <= a.target_p95)
        print(f"  피크 {rps}건/초에서 p95 {a.target_p95:.1f}s 이하: 약 {n:,d}건")


if __name__ == "__main__":
    main()
