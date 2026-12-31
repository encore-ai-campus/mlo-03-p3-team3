"""빈도 제한 (BE-CORE-09).

프로세스 메모리 카운터라서 FastAPI 2대면 서버마다 따로 센다. 한 서버의 프로세스끼리는 함께 센다.
공유 저장소(Redis 또는 DB)는 API 명세 Q-3 결정 후 이 모듈 안에서만 바꾼다.
"""

import math
import time
from collections import defaultdict, deque
from threading import Lock

from tmi_sns.common.peers import peers
from tmi_sns.core.errors import AppError


class RateLimiter:
    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = Lock()

    def _prune(self, key: str, window: float, now: float) -> deque[float]:
        hits = self._hits[key]
        while hits and hits[0] <= now - window:
            hits.popleft()
        return hits

    def check(self, key: str, limit: int, window: float) -> None:
        """이미 limit번 기록됐으면 429. 기록은 하지 않는다."""
        now = time.monotonic()
        with self._lock:
            hits = self._prune(key, window, now)
            if len(hits) >= limit:
                retry_after = max(1, math.ceil(hits[0] + window - now))
                raise AppError(
                    429,
                    "RATE_LIMITED",
                    "요청이 너무 많습니다. 잠시 후 다시 시도해 주세요.",
                    headers={"Retry-After": str(retry_after)},
                )

    def hit(self, key: str, window: float) -> None:
        self.record(key, window)
        peers.send("hit", key, window)

    def record(self, key: str, window: float) -> None:
        now = time.monotonic()
        with self._lock:
            self._prune(key, window, now).append(now)

    def consume(self, key: str, limit: int, window: float) -> None:
        """확인과 기록을 한 번에 한다(글쓰기처럼 시도 자체를 세는 경우)."""
        self.check(key, limit, window)
        self.hit(key, window)

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


limiter = RateLimiter()
peers.on("hit", limiter.record)
