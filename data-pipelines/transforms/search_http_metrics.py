"""SNS Uvicorn의 검색 응답만 세는 선택형 로깅 처리기. 요청 내용은 보관하지 않는다."""

import logging
import os
from datetime import UTC, datetime
from pathlib import Path
from threading import Event, Thread

from search_metrics import publish


class SearchResponses(logging.Handler):
    def __init__(self):
        super().__init__()
        self.path = Path(os.environ["SEARCH_HTTP_METRICS_FILE"])
        if self.path.suffix != ".prom":
            raise ValueError("SEARCH_HTTP_METRICS_FILE에 .prom 경로를 지정하세요.")
        self.requests = 0
        self.failures = 0
        self.stop = Event()
        self.worker = Thread(target=self._run, name="search-http-metrics", daemon=True)
        self.worker.start()

    def emit(self, record):
        # uvicorn.access는 주소, 메서드, 쿼리를 포함한 경로, HTTP 버전, 상태를 넘긴다.
        # getMessage() 또는 handleError()로 원문을 만들거나 출력하지 않는다.
        args = record.args
        if (
            record.name != "uvicorn.access"
            or not isinstance(args, tuple)
            or len(args) != 5
        ):
            return
        _, method, target, _, status = args
        if (
            method != "GET"
            or not isinstance(target, str)
            or target.partition("?")[0] != "/api/search"
        ):
            return
        if isinstance(status, int) and status // 100 in (2, 5):
            self.requests += 1
            self.failures += status >= 500

    def snapshot(self):
        with self.lock:
            values = {"requests_total": self.requests, "failures_total": self.failures}
        publish(self.path, "api", values, datetime.now(UTC))

    def _run(self):
        while not self.stop.wait(15):
            try:
                self.snapshot()
            except OSError:
                # 검색은 계속 처리한다. 수집 시각이 오래된 파일은 경보에서 제외한다.
                logging.getLogger(__name__).warning("검색 응답 집계 파일 저장 실패")

    def close(self):
        self.stop.set()
        super().close()
