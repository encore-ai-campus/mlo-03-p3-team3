"""TMI 통합 검색(/api/search)과 추천 피드(/api/feed) 부하 시나리오.

- 경로: HAProxy(https://192.168.0.201) → fastapi-01/02 → MariaDB(206)
- 검색 제한이 회원별 1분 60회라서 가상 사용자마다 다른 계정으로 로그인한다.
- 검색어 출처(QUERY_SOURCE)
  - persona: 페르소나 관심사 기반 한국어 검색어(plan_day.py와 같은 분포). seed_tmi.py로 넣은 데이터용
  - import(기본): 6종 분류 검색어(queries.py). 운영 DB에서 뽑은 파일이 있으면 그것(2026-12-21~22 측정 분포),
    없으면 페르소나 검색어로 흉내 낸다
- 부하 모양(LT_MODE)
  - steady(기본): -u 명이 각자 PER_USER_RPS로 검색. 지속 부하용
  - ladder: LT_STEPS 사용자 수를 LT_STEP_SEC씩 올리고 LT_ROUNDS회 반복. p95 5초 또는 실패 5%를 넘으면
    그 회차 남은 단계를 건너뛴다(운영 대상 보호). 이때 -u/-t는 무시된다.
- 대상(LT_TARGET): search(기본), feed(추천 피드), mix(검색 8 : 피드 2)
  - feed는 새로 섞는 첫 쪽과 커서로 이어 받는 다음 쪽을 반반 보낸다
- 요청마다 (시각, 회차, 단계 사용자 수, 분류, scope, 응답시간, 상태)를 LT_OUT/requests.csv에 남긴다 → analyze.py

  locust -f locustfile.py --host https://192.168.0.201 --headless -u 5 -r 1 -t 20m      # steady
  LT_MODE=ladder locust -f locustfile.py --host https://192.168.0.201 --headless          # ladder
"""

import csv
import itertools
import os
import random
import sys
import time
from pathlib import Path

from locust import HttpUser, LoadTestShape, constant_throughput, events, task

HERE = Path(__file__).resolve().parent
PERSONA_DIR = HERE.parent / "personas"
sys.path.insert(0, str(PERSONA_DIR))
from plan_day import search_query  # noqa: E402
from queries import CATEGORY_WEIGHTS, SCOPE_WEIGHTS, load_queries  # noqa: E402

LOAD_PASSWORD = os.environ["LOAD_PASSWORD"]  # 부하용 계정 공통 비밀번호. 저장소·파일에 쓰지 않는다.
QUERY_SOURCE = os.getenv("QUERY_SOURCE", "import")
MODE = os.getenv("LT_MODE", "steady")
TARGET = os.getenv("LT_TARGET", "search")
if TARGET not in ("search", "feed", "mix"):
    raise SystemExit(f"LT_TARGET은 search, feed, mix 중 하나입니다: {TARGET}")
PER_USER_RPS = float(os.getenv("PER_USER_RPS", "0.5" if MODE == "ladder" else str(1 / 30)))

# 계정: LT_ACCOUNTS 파일(한 줄에 이메일 하나)이 있으면 그 계정을, 없으면 seed_tmi.py의 load{n}@example.test
_acc_file = os.getenv("LT_ACCOUNTS")
ACCOUNTS = (
    Path(_acc_file).read_text(encoding="utf-8").split()
    if _acc_file
    else [f"load{n}@example.test" for n in range(1, int(os.getenv("LOAD_USERS", "5000")) + 1)]
)
_acc_iter = itertools.cycle(random.Random(7).sample(ACCOUNTS, len(ACCOUNTS)))

IMPORT_QUERIES = load_queries()
if QUERY_SOURCE == "persona":
    _pcsv = os.getenv("PERSONA_CSV", str(PERSONA_DIR / "personas_v2_10000.csv"))
    PERSONAS = list(csv.DictReader(open(_pcsv, encoding="utf-8-sig")))

RNG = random.Random()
OUT = Path(os.getenv("LT_OUT", HERE / "out"))
OUT.mkdir(parents=True, exist_ok=True)
_fh = open(OUT / "requests.csv", "a", newline="", encoding="utf-8")
_w = csv.writer(_fh)
if _fh.tell() == 0:
    _w.writerow(["ts", "round", "step_users", "category", "scope", "ms", "status"])
_state = {"round": 0, "users": 0, "abort_round": False}
_window: list[tuple[float, float, bool]] = []  # (시각, ms, 성공) 중단 판정용


def _pick(weights: dict) -> str:
    return RNG.choices(list(weights), weights=list(weights.values()))[0]


class Searcher(HttpUser):
    wait_time = constant_throughput(PER_USER_RPS)
    network_timeout = 60
    connection_timeout = 10

    def on_start(self):
        self.cursor = None
        self.client.verify = False  # 사설 인증서
        if QUERY_SOURCE == "persona":
            self.persona = RNG.choice(PERSONAS)
        r = self.client.post(
            "/api/auth/login",
            name="/api/auth/login",
            json={"email": next(_acc_iter), "password": LOAD_PASSWORD},
        )
        r.raise_for_status()

    def _query(self) -> tuple[str, str]:
        if QUERY_SOURCE == "persona":
            return "persona", search_query(RNG, self.persona)
        cat = _pick(CATEGORY_WEIGHTS)
        return cat, RNG.choice(IMPORT_QUERIES[cat])

    @task
    def act(self):
        if TARGET == "feed" or (TARGET == "mix" and RNG.random() < 0.2):
            self.feed()
        else:
            self.search()

    def search(self):
        cat, q = self._query()
        scope = _pick(SCOPE_WEIGHTS)
        params = {"q": q, "scope": scope, "limit": 20}
        self._get("/api/search", params, f"search:{scope}:{cat}", cat, scope)

    def feed(self):
        params, cat = {"tab": "recommended", "limit": 20}, "feed-first"
        if self.cursor and RNG.random() < 0.5:
            params["cursor"], cat = self.cursor, "feed-next"
        body = self._get("/api/feed", params, f"feed:{cat}", cat, "recommended")
        self.cursor = body.get("next_cursor") if body else None

    def _get(self, path: str, params: dict, name: str, cat: str, scope: str) -> dict | None:
        t0 = time.perf_counter()
        with self.client.get(path, params=params, name=name, catch_response=True) as r:
            ms = (time.perf_counter() - t0) * 1000
            ok = r.status_code == 200
            if not ok:
                r.failure(f"HTTP {r.status_code}")
            body = r.json() if ok else None
        now = time.time()
        _w.writerow(
            [f"{now:.3f}", _state["round"], _state["users"], cat, scope, f"{ms:.1f}", r.status_code]
        )
        _window.append((now, ms, ok))
        return body


@events.quitting.add_listener
def _close(environment, **kw):
    _fh.flush()
    _fh.close()


if MODE == "ladder":

    class Ladder(LoadTestShape):
        """회차마다 STEPS를 STEP_SEC씩 올리고 COOLDOWN 동안 0명으로 쉰다."""

        STEPS = [int(x) for x in os.getenv("LT_STEPS", "2,4,6,8,12,16,24").split(",")]
        STEP_SEC = int(os.getenv("LT_STEP_SEC", "180"))
        ROUNDS = int(os.getenv("LT_ROUNDS", "2"))
        COOLDOWN = int(os.getenv("LT_COOLDOWN", "60"))
        ABORT_P95_MS, ABORT_FAIL = 5000, 0.05

        def __init__(self):
            super().__init__()
            self.plan = []
            for rnd in range(1, self.ROUNDS + 1):
                self.plan += [(rnd, u, self.STEP_SEC) for u in self.STEPS]
                self.plan.append((rnd, 0, self.COOLDOWN))
            self.i, self.t_step = 0, None

        def tick(self):
            now = time.time()
            if self.t_step is None:
                self.t_step = now
            while self.i < len(self.plan):
                rnd, u, dur = self.plan[self.i]
                if _state["abort_round"] and u and rnd == _state["round"]:
                    self.i, self.t_step = self.i + 1, now
                    continue
                if now - self.t_step < dur:
                    break
                self.i, self.t_step = self.i + 1, now
                _fh.flush()
                if self.i < len(self.plan) and self.plan[self.i][0] != rnd:
                    _state["abort_round"] = False
            if self.i >= len(self.plan):
                return None
            rnd, u, _ = self.plan[self.i]
            _state.update(round=rnd, users=u)
            # 단계 시작 60초 뒤부터 최근 30초로 중단 판정. 서버가 멈추면 응답 자체가 줄어드므로
            # 필요한 표본을 적게 둔다(1명이 30초에 약 15건).
            recent = [x for x in _window[-5000:] if x[0] > now - 30]
            if u and now - self.t_step > 60 and len(recent) >= 10:
                ms = sorted(x[1] for x in recent)
                p95 = ms[int(len(ms) * 0.95) - 1]
                fail = 1 - sum(x[2] for x in recent) / len(recent)
                if p95 > self.ABORT_P95_MS or fail > self.ABORT_FAIL:
                    print(
                        f"[ladder] round {rnd} limit at {u} users: p95={p95:.0f}ms fail={fail:.1%}",
                        flush=True,
                    )
                    _state["abort_round"] = True
                    return (0, 50)
            return (u, 5)
