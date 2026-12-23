"""게시물이 늘 때 MariaDB 검색과 Elasticsearch 검색의 추정치를 나란히 계산한다.

2026-12-22 v0.10.0 측정에서 검색 1건이 쓴 CPU로 맞췄다. 대기 시간 계산은 capacity.py와 같다.
- MariaDB: 비용의 71%가 게시물 수에 비례한다(capacity.py와 같은 임시 DB 측정).
- Elasticsearch: 게시물을 늘려 재지 않았다. 비용이 그대로인 경우(최선)와 정비례해 느는 경우(최악)를
  범위로 보여 준다. 임시로 한 대에 구성한 ES의 값이라, 구성을 바꾸면 다시 재서 맞춰야 한다.

  python growth.py
"""

import math

from capacity import N0, P95_SERVICE, P95_WAIT, SCAN_SHARE, SCENARIOS, erlang_c, fmt_s

CORES = 2  # MariaDB와 ES 서버 모두 2 vCPU
MARIADB_CPU = 0.151  # 검색 1건이 쓰는 MariaDB 서버 CPU(초)
ES_CPU = 0.0028  # 검색 1건이 쓰는 ES 서버 CPU(초)
MARIADB_BASE, ES_BASE = 0.03, 0.12  # 대기와 검색을 뺀 나머지 응답 시간(초)


def p95(cpu: float, rps: float, base: float) -> float:
    if rps * cpu >= CORES:
        return math.inf
    wait = erlang_c(CORES, rps * cpu) * cpu / (CORES - rps * cpu)
    return base + P95_SERVICE * cpu + P95_WAIT * wait


def main() -> None:
    print("| 시점 | 게시물 | 피크 | MariaDB 상한 | MariaDB p95 | ES p95 최선 | ES p95 최악 |")
    print("|---|---:|---:|---:|---:|---:|---:|")
    for name, posts, peak in SCENARIOS:
        db = MARIADB_CPU * (1 - SCAN_SHARE + SCAN_SHARE * posts / N0)
        best, worst = p95(ES_CPU, peak, ES_BASE), p95(ES_CPU * posts / N0, peak, ES_BASE)
        cells = [f"{CORES / db:.2f}건/초", fmt_s(p95(db, peak, MARIADB_BASE)), fmt_s(best)]
        print("|", " | ".join([name, f"{posts:,}", f"{peak}건/초", *cells, fmt_s(worst)]), "|")


if __name__ == "__main__":
    main()
